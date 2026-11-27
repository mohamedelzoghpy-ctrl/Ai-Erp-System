"""قوائم المواد (BOM) بمسار تشغيل المراحل — مقسّم من manufacturing.py (تدقيق 2026-11-20)."""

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

boms = APIRouter(prefix="/boms", tags=["manufacturing"], dependencies=[Depends(get_current_user)])

# ---------------------------------------------------------------- BOMs
@boms.get("", response_model=List[schemas.BomOut])
def list_boms(
    product_id: Optional[int] = None,
    active_only: bool = False,
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    q = db.query(models.Bom).filter(models.Bom.company_id == db.info["company_id"])
    if product_id is not None:
        q = q.filter(models.Bom.product_id == product_id)
    if active_only:
        q = q.filter(models.Bom.is_active.is_(True))
    rows = q.order_by(models.Bom.id.desc()).all()
    return [_bom_out(db, b) for b in rows]


@boms.post("", response_model=schemas.BomOut, status_code=status.HTTP_201_CREATED)
def create_bom(payload: schemas.BomCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    company_id = db.info["company_id"]
    product = db.get(models.Product, payload.product_id)
    if product is None or product.company_id != company_id:
        raise HTTPException(422, "المنتج غير موجود")
    if any(item.component_id == payload.product_id for item in payload.items):
        raise HTTPException(422, "المنتج النهائي لا يمكن أن يكون مكوّنًا في قائمته")
    component_ids = [item.component_id for item in payload.items]
    if len(component_ids) != len(set(component_ids)):
        raise HTTPException(422, "لا يمكن تكرار نفس المكوّن في القائمة")
    for cid in component_ids:
        comp = db.get(models.Product, cid)
        if comp is None or comp.company_id != company_id:
            raise HTTPException(422, f"المكوّن {cid} غير موجود")
    version = payload.version.strip() or "v1"
    dup = db.query(models.Bom).filter(
        models.Bom.company_id == company_id,
        models.Bom.product_id == payload.product_id,
        models.Bom.version == version,
    ).first()
    if dup is not None:
        raise HTTPException(422, f"الإصدار «{version}» موجود بالفعل للمنتج «{product.name}» — اختر إصدارًا آخر أو عدّل القائمة القائمة")
    if payload.is_active:
        # تفعيل إصدار واحد لكل منتج: أوقف إصدارات المنتج الأخرى
        db.query(models.Bom).filter(
            models.Bom.company_id == company_id,
            models.Bom.product_id == payload.product_id,
            models.Bom.is_active.is_(True),
        ).update({"is_active": False}, synchronize_session=False)
    _validate_bom_operations(db, company_id, payload.operations)
    op_seqs = {op.seq for op in payload.operations}
    for item in payload.items:
        if item.operation_seq is not None and item.operation_seq not in op_seqs:
            raise HTTPException(422, f"المكوّن مرتبط بمرحلة {item.operation_seq} غير موجودة في مسار التشغيل")

    if payload.valid_from and payload.valid_to and payload.valid_from > payload.valid_to:
        raise HTTPException(422, "بداية السريان بعد نهايته")
    bom = models.Bom(
        company_id=company_id,  # type: ignore
        product_id=payload.product_id,  # type: ignore
        version=payload.version.strip() or "v1",  # type: ignore
        output_qty=int(payload.output_qty),  # type: ignore
        is_active=payload.is_active,  # type: ignore
        valid_from=payload.valid_from,  # type: ignore
        valid_to=payload.valid_to,  # type: ignore
        notes=payload.notes,  # type: ignore
        created_by=user.id,  # type: ignore
    )
    db.add(bom)
    db.flush()
    for item in payload.items:
        db.add(models.BomItem(
            company_id=company_id,  # type: ignore
            bom_id=bom.id,  # type: ignore
            component_id=item.component_id,  # type: ignore
            qty_per_output=item.qty_per_output,  # type: ignore
            scrap_pct=item.scrap_pct,  # type: ignore
            substitute_product_id=item.substitute_product_id,  # type: ignore
            operation_seq=item.operation_seq,  # type: ignore
            notes=item.notes,  # type: ignore
        ))
    for op in payload.operations:
        db.add(models.BomOperation(
            company_id=company_id,  # type: ignore
            bom_id=bom.id,  # type: ignore
            seq=op.seq,
            name=op.name.strip(),
            work_center_id=op.work_center_id,
            run_minutes_per_unit=q3(op.run_minutes_per_unit),  # type: ignore
            notes=op.notes,
        ))
    db.commit()
    db.refresh(bom)
    audit(db, user, "create", "bom", bom, f"{product.name} · {bom.version} · {len(payload.items)} مكوّن · {len(payload.operations)} مرحلة")
    db.refresh(bom)
    return _bom_out(db, bom)


@boms.get("/{bom_id}", response_model=schemas.BomOut)
def get_bom(bom_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    bom = db.get(models.Bom, bom_id)
    if bom is None or bom.company_id != db.info["company_id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"BOM {bom_id} not found")
    return _bom_out(db, bom)


@boms.post("/{bom_id}/copy", response_model=schemas.BomOut, status_code=status.HTTP_201_CREATED)
def copy_bom(
    bom_id: int,
    payload: schemas.BomCopyIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """نسخ قائمة مواد إلى إصدار جديد: بنود ومسار تشغيل مطابقان — أساس تعديل القوائم دون فقدان التاريخ."""
    company_id = db.info["company_id"]
    src_bom = db.get(models.Bom, bom_id)
    if src_bom is None or src_bom.company_id != company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"BOM {bom_id} not found")
    version = (payload.version or "").strip()
    if not version:
        existing = db.query(models.Bom).filter(
            models.Bom.company_id == company_id, models.Bom.product_id == src_bom.product_id
        ).all()
        n = len(existing) + 1
        while any(b.version == f"v{n}" for b in existing):
            n += 1
        version = f"v{n}"
    dup = db.query(models.Bom).filter(
        models.Bom.company_id == company_id,
        models.Bom.product_id == src_bom.product_id,
        models.Bom.version == version,
    ).first()
    if dup is not None:
        raise HTTPException(422, f"الإصدار «{version}» موجود بالفعل للمنتج — اختر إصدارًا آخر")
    if payload.is_active:
        db.query(models.Bom).filter(
            models.Bom.company_id == company_id,
            models.Bom.product_id == src_bom.product_id,
            models.Bom.is_active.is_(True),
        ).update({"is_active": False}, synchronize_session=False)
    new_bom = models.Bom(
        company_id=company_id,  # type: ignore
        product_id=src_bom.product_id,  # type: ignore
        version=version,  # type: ignore
        output_qty=src_bom.output_qty,  # type: ignore
        is_active=payload.is_active,  # type: ignore
        notes=src_bom.notes,  # type: ignore
        created_by=user.id,
    )
    db.add(new_bom)
    db.flush()
    for it in src_bom.items:
        db.add(models.BomItem(
            company_id=company_id, bom_id=new_bom.id, component_id=it.component_id,
            qty_per_output=it.qty_per_output, scrap_pct=it.scrap_pct, substitute_product_id=it.substitute_product_id,
            operation_seq=it.operation_seq, notes=it.notes,
        ))
    for op in src_bom.operations:
        db.add(models.BomOperation(
            company_id=company_id, bom_id=new_bom.id, seq=op.seq, name=op.name,
            work_center_id=op.work_center_id, run_minutes_per_unit=op.run_minutes_per_unit, notes=op.notes,
        ))
    db.commit()
    db.refresh(new_bom)
    audit(db, user, "copy", "bom", new_bom, f"نسخ {src_bom.version} → {new_bom.version}")
    return _bom_out(db, new_bom)


@boms.get("/{bom_id}/cost-rollup", response_model=schemas.BomCostRollupOut)
def bom_cost_rollup(bom_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    """التكلفة المعيارية المجمّعة للقائمة عبر كل المستويات: المكوّن له قائمة سارية تُستخدم
    تكلفته المجمّعة (لكل وحدة ناتج) وإلا تكلفة شرائه المسجلة — مع كشف الدوران."""
    company_id = db.info["company_id"]
    bom = db.get(models.Bom, bom_id)
    if bom is None or bom.company_id != company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "قائمة المواد غير موجودة")

    rollup_cache: dict = {}

    def component_unit_cost(pid: int, chain: tuple) -> Decimal:
        if pid in chain:
            raise HTTPException(422, "قوائم المواد دائرية — لا يمكن حساب التكلفة المجمّعة")
        if pid in rollup_cache:
            return rollup_cache[pid]
        child = _bom_window_query(db, company_id, pid, date.today()).first()
        if child is not None and child.id != bom_id and child.items:
            cost = _bom_unit_cost(child, chain + (pid,))
            rollup_cache[pid] = cost
            return cost
        comp = db.get(models.Product, pid)
        cost = dec(comp.cost_price) if comp else Decimal("0")
        rollup_cache[pid] = cost
        return cost

    def _bom_unit_cost(b: models.Bom, chain: tuple) -> Decimal:
        output = max(dec(b.output_qty), Decimal("1"))
        total = Decimal("0")
        for item in b.items:
            uc = component_unit_cost(item.component_id, chain)
            total += dec(item.qty_per_output) * (1 + dec(item.scrap_pct) / 100) * uc
        return (total / output).quantize(Decimal("0.0001"))

    lines = []
    total = Decimal("0")
    for item in bom.items:
        comp = db.get(models.Product, item.component_id)
        child = _bom_window_query(db, company_id, item.component_id, date.today()).first()
        if child is not None and child.id != bom.id and child.items:
            source = "own_bom"
            uc = component_unit_cost(item.component_id, (bom.product_id,))
        else:
            source = "cost_price"
            uc = component_unit_cost(item.component_id, (bom.product_id,))
        line_cost = (dec(item.qty_per_output) * (1 + dec(item.scrap_pct) / 100) * uc).quantize(Decimal("0.0001"))
        total += line_cost
        lines.append(schemas.BomCostRollupLine(
            component_id=item.component_id, component_name=comp.name if comp else None,
            qty_per_output=dec(item.qty_per_output), scrap_pct=dec(item.scrap_pct),
            source=source, unit_cost=uc.quantize(Decimal("0.0001")), line_cost=line_cost,
        ))
    output = max(dec(bom.output_qty), Decimal("1"))
    return schemas.BomCostRollupOut(
        bom_id=bom.id, product_id=bom.product_id, product_name=bom.product.name if bom.product else None,
        output_qty=dec(bom.output_qty), unit_cost=(total / output).quantize(Decimal("0.0001")), lines=lines,
    )


@boms.get("/{bom_id}/mrp-simulate")
def simulate_bom_mrp(
    bom_id: int,
    qty_planned: float = Query(gt=0, description="الكمية المخطط إنتاجها"),
    raw_warehouse_id: Optional[int] = Query(default=None, description="مخزن الخامات (اختياري)"),
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    """محاكي تخطيط الاحتياجات من المواد (MRP Simulation):
    يفكك بنود شجرة المواد للكمية المخططة ويقارنها بالرصيد المتاح حالياً في المخزن
    ويحدد بدقة الكمية المطلوبة، المتوفرة، العجز الصافي، والتكلفة التقديرية للشراء."""
    company_id = db.info["company_id"]
    bom = db.get(models.Bom, bom_id)
    if bom is None or bom.company_id != company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"BOM {bom_id} not found")
    
    out_qty = max(dec(bom.output_qty), Decimal("1"))
    ratio = dec(qty_planned) / out_qty

    lines = []
    total_shortage_cost = Decimal("0")
    has_shortage = False

    for item in sorted(bom.items, key=lambda it: it.id):
        component = db.get(models.Product, item.component_id)
        if component is None:
            continue
        
        # الكمية المطلوبة شاملة نسبة الهالك المتوقعة في الـ BOM
        scrap_mult = 1 + (dec(item.scrap_pct) / Decimal("100"))
        required = q3(dec(item.qty_per_output) * scrap_mult * ratio)
        
        # الرصيد المتاح حالياً
        if raw_warehouse_id is not None:
            avail = stock.available(db, component.id, raw_warehouse_id)
        else:
            avail = stock.total_available(db, component.id)
        avail = q3(avail)

        shortage = q3(max(Decimal("0"), required - avail))
        unit_cost = dec(component.cost_price or 0)
        est_cost = q3(shortage * unit_cost)
        if shortage > 0:
            has_shortage = True
            total_shortage_cost += est_cost

        lines.append({
            "component_id": component.id,
            "component_name": component.name,
            "component_sku": component.sku,
            "unit": component.unit or "وحدة",
            "qty_per_output": float(item.qty_per_output),
            "scrap_pct": float(item.scrap_pct),
            "required_qty": float(required),
            "available_qty": float(avail),
            "shortage_qty": float(shortage),
            "unit_cost": float(unit_cost),
            "estimated_purchase_cost": float(est_cost),
            "has_shortage": shortage > 0,
        })

    return {
        "bom_id": bom.id,
        "product_id": bom.product_id,
        "product_name": bom.product.name if bom.product else None,
        "bom_version": bom.version,
        "qty_planned": float(qty_planned),
        "warehouse_id": raw_warehouse_id,
        "can_produce_immediately": not has_shortage,
        "total_shortage_cost": float(total_shortage_cost),
        "items": lines,
    }


@boms.patch("/{bom_id}", response_model=schemas.BomOut)
def update_bom(bom_id: int, payload: schemas.BomCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    bom = db.get(models.Bom, bom_id)
    if bom is None or bom.company_id != db.info["company_id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"BOM {bom_id} not found")
    if payload.product_id != bom.product_id:
        used = db.query(models.ProductionOrder).filter(models.ProductionOrder.bom_id == bom.id).count()
        if used:
            raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن تغيير منتج قائمة مستخدمة في أوامر تصنيع — أنشئ قائمة جديدة للمنتج الآخر")
    product = db.get(models.Product, payload.product_id)
    if product is None or product.company_id != db.info["company_id"]:
        raise HTTPException(422, "المنتج غير موجود")
    if any(item.component_id == payload.product_id for item in payload.items):
        raise HTTPException(422, "المنتج النهائي لا يمكن أن يكون مكوّنًا في قائمته")
    component_ids = [item.component_id for item in payload.items]
    if len(component_ids) != len(set(component_ids)):
        raise HTTPException(422, "لا يمكن تكرار نفس المكوّن في القائمة")
    new_version = payload.version.strip() or bom.version
    dup = db.query(models.Bom).filter(
        models.Bom.company_id == bom.company_id,
        models.Bom.product_id == payload.product_id,
        models.Bom.version == new_version,
        models.Bom.id != bom.id,
    ).first()
    if dup is not None:
        raise HTTPException(422, f"الإصدار «{new_version}» مستخدم بالفعل في قائمة أخرى لنفس المنتج — اختر إصدارًا آخر")
    if payload.is_active and not bom.is_active:
        db.query(models.Bom).filter(
            models.Bom.company_id == db.info["company_id"],
            models.Bom.product_id == payload.product_id,
            models.Bom.id != bom.id,
            models.Bom.is_active.is_(True),
        ).update({"is_active": False}, synchronize_session=False)
    _validate_bom_operations(db, bom.company_id, payload.operations)
    op_seqs = {op.seq for op in payload.operations}
    for item in payload.items:
        if item.operation_seq is not None and item.operation_seq not in op_seqs:
            raise HTTPException(422, f"المكوّن مرتبط بمرحلة {item.operation_seq} غير موجودة في مسار التشغيل")

    bom.product_id = payload.product_id  # type: ignore
    bom.version = payload.version.strip() or bom.version  # type: ignore
    bom.output_qty = q3(payload.output_qty)  # type: ignore
    if payload.valid_from and payload.valid_to and payload.valid_from > payload.valid_to:
        raise HTTPException(422, "بداية السريان بعد نهايته")
    bom.is_active = payload.is_active
    bom.valid_from = payload.valid_from
    bom.valid_to = payload.valid_to  # type: ignore
    bom.notes = payload.notes  # type: ignore
    bom.items.clear()
    bom.operations.clear()
    db.flush()
    for item in payload.items:
        db.add(models.BomItem(
            company_id=bom.company_id,  # type: ignore
            bom_id=bom.id,  # type: ignore
            component_id=item.component_id,  # type: ignore
            qty_per_output=item.qty_per_output,  # type: ignore
            scrap_pct=item.scrap_pct,  # type: ignore
            substitute_product_id=item.substitute_product_id,  # type: ignore
            operation_seq=item.operation_seq,  # type: ignore
            notes=item.notes,  # type: ignore
        ))
    for op in payload.operations:
        db.add(models.BomOperation(
            company_id=bom.company_id,  # type: ignore
            bom_id=bom.id,  # type: ignore
            seq=op.seq,
            name=op.name.strip(),
            work_center_id=op.work_center_id,
            run_minutes_per_unit=q3(op.run_minutes_per_unit),  # type: ignore
            notes=op.notes,
        ))
    audit(db, user, "update", "bom", bom, f"{product.name} · {bom.version} · {len(payload.items)} مكوّن · {len(payload.operations)} مرحلة")
    db.commit()
    db.refresh(bom)
    return _bom_out(db, bom)


@boms.delete("/{bom_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_bom(bom_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    bom = db.get(models.Bom, bom_id)
    if bom is None or bom.company_id != db.info["company_id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"BOM {bom_id} not found")
    used = db.query(models.ProductionOrder).filter(models.ProductionOrder.bom_id == bom_id).count()
    if used:
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن حذف القائمة — مستخدمة في أوامر تصنيع")
    audit(db, user, "delete", "bom", bom, f"{bom.version}")
    db.delete(bom)
    db.commit()
    return None
