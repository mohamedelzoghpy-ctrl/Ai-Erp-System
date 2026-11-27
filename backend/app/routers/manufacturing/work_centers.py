"""مراكز التشغيل — مقسّم من manufacturing.py (تدقيق 2026-11-20)."""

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

work_centers = APIRouter(prefix="/work-centers", tags=["manufacturing"], dependencies=[Depends(get_current_user)])

# ---------------------------------------------------------------- Work centers (مراكز التشغيل)
@work_centers.get("", response_model=List[schemas.WorkCenterOut])
def list_work_centers(
    active_only: bool = False,
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    q = db.query(models.WorkCenter).filter(models.WorkCenter.company_id == db.info["company_id"])
    if active_only:
        q = q.filter(models.WorkCenter.is_active.is_(True))
    return q.order_by(models.WorkCenter.id).all()


@work_centers.post("", response_model=schemas.WorkCenterOut, status_code=status.HTTP_201_CREATED)
def create_work_center(payload: schemas.WorkCenterIn, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    company_id = db.info["company_id"]
    name = payload.name.strip()
    existing = db.query(models.WorkCenter).filter(models.WorkCenter.company_id == company_id, models.WorkCenter.name == name).first()
    if existing:
        raise HTTPException(status.HTTP_409_CONFLICT, "مركز تشغيل بنفس الاسم موجود بالفعل")
    wc = models.WorkCenter(
        company_id=company_id,  # type: ignore
        name=name,  # type: ignore
        capacity_per_hour=q3(payload.capacity_per_hour) if payload.capacity_per_hour is not None else None,
        hourly_cost=payload.hourly_cost,
        notes=payload.notes,
    )
    db.add(wc)
    db.commit()
    db.refresh(wc)
    audit(db, user, "create", "work_center", wc, name)
    return wc


@work_centers.patch("/{wc_id}", response_model=schemas.WorkCenterOut)
def update_work_center(wc_id: int, payload: schemas.WorkCenterIn, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    wc = db.get(models.WorkCenter, wc_id)
    if wc is None or wc.company_id != db.info["company_id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Work center {wc_id} not found")
    name = payload.name.strip()
    dup = db.query(models.WorkCenter).filter(models.WorkCenter.company_id == wc.company_id, models.WorkCenter.name == name, models.WorkCenter.id != wc.id).first()
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, "مركز تشغيل بنفس الاسم موجود بالفعل")
    wc.name = name  # type: ignore
    wc.capacity_per_hour = q3(payload.capacity_per_hour) if payload.capacity_per_hour is not None else None
    wc.hourly_cost = payload.hourly_cost
    wc.notes = payload.notes
    audit(db, user, "update", "work_center", wc, name)
    db.commit()
    db.refresh(wc)
    return wc


@work_centers.delete("/{wc_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_work_center(wc_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    wc = db.get(models.WorkCenter, wc_id)
    if wc is None or wc.company_id != db.info["company_id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Work center {wc_id} not found")
    used_ops = db.query(models.BomOperation).filter(models.BomOperation.work_center_id == wc_id).count()
    used_order_ops = db.query(models.ProductionOrderOperation).filter(models.ProductionOrderOperation.work_center_id == wc_id).count()
    if used_ops or used_order_ops:
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن حذف مركز التشغيل — مرتبط بعمليات في مسارات أو أوامر")
    audit(db, user, "delete", "work_center", wc, wc.name)
    db.delete(wc)
    db.commit()
    return None
