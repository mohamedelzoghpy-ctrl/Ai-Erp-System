"""خطوط الإنتاج والتوقفات و OEE — مقسّم من manufacturing.py (تدقيق 2026-11-20)."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
import os

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ... import models, schemas, stock
from ...accounting import AccountingEngine, link_party_coa, local_today, seed_default_coa
from ...audit import audit
from ...codegen import unique_code
from ...database import get_db
from ...deps import get_current_user, require_manager
from ...pagination import paginate
from ...stock import available as stock_available
from ...stock import dec, move_stock, q3

from .shared import (
    _account_id_by_code,
    _mfg_accounts,
    _stamped,
    _locked_po_or_404,
    _bom_out,
    db_byproducts,
    _po_out,
    _po_full_out,
    _consumptions_out,
    _bom_window_query,
    _active_bom,
    _snapshot_operations,
    _snapshot_items,
    _validate_bom_operations,
    _materials_cost,
    _costs_total,
    _total_cost,
    _wip_residual,
    _post_variance,
    _finalize_wip,
    _check_warehouse_access,
    WIP_CODE,
    INVENTORY_CODE,
    VARIANCE_CODE,
    SCRAP_CODE,
    COST_ACCOUNT,
    COST_LABEL,
)

lines = APIRouter(prefix="/production-lines", tags=["manufacturing"], dependencies=[Depends(get_current_user)])

# ---------------------------------------------------------------- production lines (خطوط الإنتاج)
lines = APIRouter(prefix="/production-lines", tags=["manufacturing"], dependencies=[Depends(get_current_user)])


@lines.get("", response_model=List[schemas.ProductionLineOut])
def list_production_lines(db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    return db.query(models.ProductionLine).filter(
        models.ProductionLine.company_id == db.info["company_id"]
    ).order_by(models.ProductionLine.name).all()


@lines.post("", response_model=schemas.ProductionLineOut, status_code=status.HTTP_201_CREATED)
def create_production_line(payload: schemas.ProductionLineIn, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    company_id = db.info["company_id"]
    name = payload.name.strip()
    if not name:
        raise HTTPException(422, "اسم خط الإنتاج مطلوب")
    if db.query(models.ProductionLine).filter(
        models.ProductionLine.company_id == company_id, models.ProductionLine.name == name
    ).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "اسم خط الإنتاج مستخدم بالفعل")
    line = models.ProductionLine(
        company_id=company_id,  # type: ignore
        name=name,  # type: ignore
        capacity_per_hour=payload.capacity_per_hour,  # type: ignore
        hourly_cost=payload.hourly_cost,  # type: ignore
    )
    db.add(line)
    db.commit()
    db.refresh(line)
    audit(db, user, "create", "production_line", line, name)
    return line


@lines.patch("/{line_id}", response_model=schemas.ProductionLineOut)
def update_production_line(line_id: int, payload: schemas.ProductionLineIn, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    line = db.get(models.ProductionLine, line_id)
    if line is None or line.company_id != db.info["company_id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Production line {line_id} not found")
    name = payload.name.strip()
    if not name:
        raise HTTPException(422, "اسم خط الإنتاج مطلوب")
    dup = db.query(models.ProductionLine).filter(
        models.ProductionLine.company_id == db.info["company_id"],
        models.ProductionLine.name == name, models.ProductionLine.id != line_id,
    ).first()
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, "اسم خط الإنتاج مستخدم بالفعل")
    line.name = name  # type: ignore
    line.capacity_per_hour = payload.capacity_per_hour  # type: ignore
    line.hourly_cost = payload.hourly_cost  # type: ignore
    audit(db, user, "update", "production_line", line, name)
    db.commit()
    db.refresh(line)
    return line


@lines.delete("/{line_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_production_line(line_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    line = db.get(models.ProductionLine, line_id)
    if line is None or line.company_id != db.info["company_id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Production line {line_id} not found")
    used = db.query(models.ProductionOrder).filter(models.ProductionOrder.production_line_id == line_id).count()
    if used:
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن حذف الخط — مستخدم في أوامر تصنيع")
    audit(db, user, "delete", "production_line", line, line.name)  # type: ignore
    db.delete(line)
    db.commit()
    return None

# ---------------- توقفات الخطوط + OEE مبسط (المرحلة 5) ----------------
@lines.post("/{line_id}/downtimes", response_model=schemas.DowntimeOut, status_code=201)
def create_downtime(
    line_id: int,
    payload: schemas.DowntimeIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """تسجيل توقف خط: السبب + البداية + النهاية (أو الدقائق). النهاية غائبة = توقف مستمر."""
    company_id = db.info["company_id"]
    line = db.get(models.ProductionLine, line_id)
    if line is None or line.company_id != company_id:
        raise HTTPException(404, "خط الإنتاج غير موجود")
    # Keep SQLite and PostgreSQL on the same UTC timeline for shift reservations.
    from ...exports import LOCAL_TZ
    for field in ("started_at", "ended_at"):
        value = getattr(payload, field)
        if value is not None:
            if value.tzinfo is None:
                value = value.replace(tzinfo=LOCAL_TZ)
            setattr(payload, field, value.astimezone(timezone.utc))
    if payload.ended_at is not None and payload.ended_at <= payload.started_at:
        raise HTTPException(422, "نهاية التوقف قبل بدايته")
    if payload.ended_at is None and payload.minutes is None:
        raise HTTPException(422, "أدخل نهاية التوقف أو المدة بالدقائق")
    minutes = payload.minutes
    if payload.ended_at is not None:
        minutes = int((payload.ended_at - payload.started_at).total_seconds() // 60)
    row = models.ProductionDowntime(
        company_id=company_id, line_id=line_id,
        started_at=payload.started_at, ended_at=payload.ended_at,
        minutes=minutes, reason=payload.reason.strip(),
        notes=payload.notes, created_by=user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    audit(db, user, "create", "production_downtime", row, f"توقف {line.name}: {row.reason} — {minutes} دقيقة")
    return schemas.DowntimeOut(
        id=row.id, line_id=row.line_id, line_name=line.name,
        started_at=row.started_at, ended_at=row.ended_at, minutes=row.minutes,
        reason=row.reason, notes=row.notes,
    )


@lines.get("/{line_id}/downtimes", response_model=List[schemas.DowntimeOut])
def list_downtimes(line_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    line = db.get(models.ProductionLine, line_id)
    if line is None or line.company_id != db.info["company_id"]:
        raise HTTPException(404, "خط الإنتاج غير موجود")
    rows = db.query(models.ProductionDowntime).filter(models.ProductionDowntime.line_id == line_id).order_by(models.ProductionDowntime.started_at.desc()).all()
    return [schemas.DowntimeOut(
        id=r.id, line_id=r.line_id, line_name=line.name,
        started_at=r.started_at, ended_at=r.ended_at, minutes=r.minutes,
        reason=r.reason, notes=r.notes,
    ) for r in rows]


@lines.delete("/{line_id}/downtimes/{downtime_id}", status_code=204)
def delete_downtime(line_id: int, downtime_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = db.get(models.ProductionDowntime, downtime_id)
    if row is None or row.company_id != db.info["company_id"] or row.line_id != line_id:
        raise HTTPException(404, "التوقف غير موجود")
    db.delete(row)
    db.commit()
    audit(db, user, "delete", "production_downtime", downtime_id, f"حذف توقف #{downtime_id}")


@lines.get("/oee", response_model=List[schemas.LineOeeRow])
def lines_oee(
    date_from: Optional[date] = Query(None, description="من (بداية نافذة التوقفات)"),
    date_to: Optional[date] = None,
    hours_per_day: float = Query(16, gt=0, le=24, description="ساعات التشغيل المخططة يومياً"),
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    """OEE لكل خط: التوافر = (الزمن المخطط − التوقفات) / المخطط، والجودة = دفعات معتمدة
    QC ÷ المنتج كله (أوامر الخط في النافذة)، وOEE = التوافر × الجودة — عامل الأداء (P)
    يحتاج تتبع زمن تشغيل فعلي غير موجود بعد فلا يُختلق. التقرير يجمع التوقفات بالأسباب."""
    company_id = db.info["company_id"]
    start = datetime.combine(date_from or (date.today() - timedelta(days=30)), datetime.min.time(), tzinfo=timezone.utc)
    end = datetime.combine(date_to or date.today(), datetime.max.time(), tzinfo=timezone.utc)
    out = []
    for line in db.query(models.ProductionLine).filter(models.ProductionLine.company_id == company_id).all():
        dts = db.query(models.ProductionDowntime).filter(
            models.ProductionDowntime.line_id == line.id,
            models.ProductionDowntime.started_at >= start,
            models.ProductionDowntime.started_at <= end,
        ).all()
        downtime_minutes = sum((int(r.minutes or 0) for r in dts), 0)
        by_reason: dict = {}
        for r in dts:
            by_reason[r.reason] = by_reason.get(r.reason, 0) + int(r.minutes or 0)
        days = max(1, (end - start).days + 1)
        planned_minutes = int(days * hours_per_day * 60)
        availability = round(100.0 * (planned_minutes - downtime_minutes) / planned_minutes, 1) if planned_minutes else None
        # عامل الجودة: دفعات أوامر الخط في النافذة — المعتمد QC ÷ المنتج كله
        batch_rows = (
            db.query(models.ProductionBatch.qty, models.ProductionBatch.qc_status)
            .join(models.ProductionOrder, models.ProductionBatch.order_id == models.ProductionOrder.id)
            .filter(
                models.ProductionOrder.company_id == company_id,
                models.ProductionOrder.production_line_id == line.id,
                models.ProductionBatch.produced_at >= start,
                models.ProductionBatch.produced_at <= end,
            )
            .all()
        )
        produced_qty = sum((float(q or 0) for q, _s in batch_rows), 0.0)
        passed_qty = sum((float(q or 0) for q, s in batch_rows if s == "passed"), 0.0)
        quality_pct = round(100.0 * passed_qty / produced_qty, 1) if produced_qty > 0 else None
        oee_pct = (
            round(availability * quality_pct / 100.0, 1)
            if availability is not None and quality_pct is not None
            else None
        )
        out.append(schemas.LineOeeRow(
            line_id=line.id, line_name=line.name,
            planned_minutes=planned_minutes, downtime_minutes=downtime_minutes,
            availability_pct=availability,
            produced_qty=produced_qty, passed_qty=passed_qty,
            quality_pct=quality_pct, oee_pct=oee_pct,
            downtime_by_reason=[{"reason": k, "minutes": v} for k, v in sorted(by_reason.items(), key=lambda x: -x[1])],
            open_downtimes=sum((1 for r in dts if r.ended_at is None), 0),
        ))
    return out
