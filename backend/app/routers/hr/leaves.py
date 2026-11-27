"""HR — أنواع الإجازات والأرصدة والطلبات والاعتماد (مقسّم من hr.py الأحادي — تدقيق 2026-11-18)."""

from datetime import date
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from ... import models, schemas
from ...audit import audit
from ...database import get_db
from ...deps import get_current_user, require_manager, user_role
from ...pagination import paginate
from .common import (
    _check_leave_overlap,
    _decided_leave_request_out,
    _ensure_leave_balance,
    _leave_days,
)

router = APIRouter(prefix="/hr", tags=["hr"])


# ------------------------------------------------------------------ leave types

@router.get("/leave-types", response_model=List[schemas.HrLeaveTypeOut])
def list_leave_types(
    active_only: bool = False,
    response: Response = None,  # type: ignore[assignment]
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    q = db.query(models.HrLeaveType).filter(models.HrLeaveType.company_id == db.info["company_id"])
    if active_only:
        q = q.filter(models.HrLeaveType.is_active.is_(True))
    rows = q.order_by(models.HrLeaveType.name).all()
    response.headers["X-Total-Count"] = str(len(rows))
    return rows


@router.post("/leave-types", response_model=schemas.HrLeaveTypeOut, status_code=status.HTTP_201_CREATED)
def create_leave_type(payload: schemas.HrLeaveTypeCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    company_id = db.info["company_id"]
    name = payload.name.strip()
    if db.query(models.HrLeaveType).filter(models.HrLeaveType.company_id == company_id, models.HrLeaveType.name == name).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "نوع الإجازة مستخدم بالفعل")
    row = models.HrLeaveType(
        company_id=company_id,
        name=name,
        days_per_year=payload.days_per_year,
        is_paid=payload.is_paid,
        carry_over_days=payload.carry_over_days,
        is_active=payload.is_active,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    audit(db, user, "create", "hr_leave_type", row, f"{row.name} · {row.days_per_year} يوم/سنة")
    return row


@router.patch("/leave-types/{leave_type_id}", response_model=schemas.HrLeaveTypeOut)
def update_leave_type(leave_type_id: int, payload: schemas.HrLeaveTypeUpdate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = db.query(models.HrLeaveType).filter(models.HrLeaveType.company_id == db.info["company_id"], models.HrLeaveType.id == leave_type_id).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "نوع الإجازة غير موجود")
    data = payload.model_dump(exclude_unset=True)
    name = (data.get("name") or row.name).strip()
    if (
        db.query(models.HrLeaveType)
        .filter(models.HrLeaveType.company_id == db.info["company_id"], models.HrLeaveType.id != leave_type_id, models.HrLeaveType.name == name)
        .first()
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "نوع الإجازة مستخدم بالفعل")
    row.name = name
    row.days_per_year = data.get("days_per_year", row.days_per_year)
    row.is_paid = data.get("is_paid", row.is_paid)
    row.carry_over_days = data.get("carry_over_days", row.carry_over_days)
    row.is_active = data.get("is_active", row.is_active)
    audit(db, user, "update", "hr_leave_type", row, row.name)
    db.commit()
    db.refresh(row)
    return row


@router.delete("/leave-types/{leave_type_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_leave_type(leave_type_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = db.query(models.HrLeaveType).filter(models.HrLeaveType.company_id == db.info["company_id"], models.HrLeaveType.id == leave_type_id).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "نوع الإجازة غير موجود")
    used = db.query(models.HrLeaveRequest).filter(models.HrLeaveRequest.leave_type_id == row.id).count()
    if used:
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن الحذف: يوجد طلبات إجازة بهذا النوع — أوقف تفعيله بدلًا من ذلك")
    audit(db, user, "delete", "hr_leave_type", row.id, row.name)
    db.delete(row)
    db.commit()


# ------------------------------------------------------------------ balances

@router.get("/leave-balances", response_model=List[schemas.HrLeaveBalanceOut])
def list_leave_balances(
    year: Optional[int] = None,
    employee_id: Optional[int] = None,
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    """أرصدة الإجازات للسنة (الافتراضية سنة اليوم) — تنشأ للأذن لكل موظف نشط × نوع إجازة مفعّل."""
    company_id = db.info["company_id"]
    balance_year = year or date.today().year
    employees_q = db.query(models.HrEmployee).filter(
        models.HrEmployee.company_id == company_id,
        models.HrEmployee.is_active.is_(True),
    )
    if employee_id:
        employees_q = employees_q.filter(models.HrEmployee.id == employee_id)
    leave_types = (
        db.query(models.HrLeaveType)
        .filter(models.HrLeaveType.company_id == company_id, models.HrLeaveType.is_active.is_(True))
        .order_by(models.HrLeaveType.name)
        .all()
    )
    for emp in employees_q.all():
        for lt_model in leave_types:
            _ensure_leave_balance(db, company_id, emp, lt_model, balance_year)
    # الالتزام هنا مباشرة: الكائنات الجديدة تخرج من db.new بعد flush الداخلي
    # لـ _ensure_leave_balance، فلا يُثبت وجودها إلا بـ commit صريح.
    db.commit()
    rows = (
        db.query(models.HrLeaveBalance)
        .filter(models.HrLeaveBalance.company_id == company_id, models.HrLeaveBalance.year == balance_year)
        .order_by(models.HrLeaveBalance.employee_id, models.HrLeaveBalance.leave_type_id)
        .all()
    )
    if employee_id:
        rows = [r for r in rows if r.employee_id == employee_id]
    return rows


@router.patch("/leave-balances/{balance_id}", response_model=schemas.HrLeaveBalanceOut)
def adjust_leave_balance(balance_id: int, payload: schemas.HrLeaveBalanceAdjust, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = db.query(models.HrLeaveBalance).filter(models.HrLeaveBalance.company_id == db.info["company_id"], models.HrLeaveBalance.id == balance_id).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الرصيد غير موجود")
    data = payload.model_dump(exclude_unset=True)
    row.entitled_days = data.get("entitled_days", row.entitled_days)  # type: ignore[assignment]
    row.carried_days = data.get("carried_days", row.carried_days)  # type: ignore[assignment]
    audit(db, user, "update", "hr_leave_balance", row, f"تعديل رصيد · مُستحق {row.entitled_days} · مُرحَّل {row.carried_days}")
    db.commit()
    db.refresh(row)
    return row


# ------------------------------------------------------------------ leave requests

@router.get("/leave-requests", response_model=List[schemas.HrLeaveRequestOut])
def list_leave_requests(
    response: Response,
    employee_id: Optional[int] = None,
    request_status: Optional[str] = None,
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    q = db.query(models.HrLeaveRequest).filter(models.HrLeaveRequest.company_id == db.info["company_id"])
    if employee_id:
        q = q.filter(models.HrLeaveRequest.employee_id == employee_id)
    if request_status:
        q = q.filter(models.HrLeaveRequest.status == request_status)
    rows = paginate(q, response, skip, limit, models.HrLeaveRequest.id.desc())
    return rows


@router.post("/leave-requests", response_model=schemas.HrLeaveRequestOut, status_code=status.HTTP_201_CREATED)
def create_leave_request(payload: schemas.HrLeaveRequestCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    company_id = db.info["company_id"]
    emp = db.get(models.HrEmployee, payload.employee_id)
    if emp is None or emp.company_id != company_id or not emp.is_active:  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الموظف غير موجود أو غير نشط في هذه الشركة")
    leave_type = db.get(models.HrLeaveType, payload.leave_type_id)
    if leave_type is None or leave_type.company_id != company_id or not leave_type.is_active:  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "نوع الإجازة غير موجود أو غير مفعّل في هذه الشركة")
    if payload.to_date < payload.from_date:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "تاريخ النهاية يجب أن يكون بعد تاريخ البداية")
    _check_leave_overlap(db, company_id, payload.employee_id, payload.from_date, payload.to_date)
    row = models.HrLeaveRequest(
        company_id=company_id,
        employee_id=payload.employee_id,
        leave_type_id=payload.leave_type_id,
        from_date=payload.from_date,
        to_date=payload.to_date,
        days=_leave_days(payload.from_date, payload.to_date),
        reason=payload.reason,
        created_by=user.id,
    )
    db.add(row)
    audit(db, user, "create", "hr_leave_request", row, f"{emp.code} · {leave_type.name} · {row.days} يوم")
    db.commit()
    db.refresh(row)
    return row


@router.post("/leave-requests/{request_id}/approve", response_model=schemas.HrLeaveRequestOut)
def approve_leave_request(request_id: int, payload: schemas.HrLeaveDecision, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = (
        db.query(models.HrLeaveRequest)
        .filter(models.HrLeaveRequest.company_id == db.info["company_id"], models.HrLeaveRequest.id == request_id)
        .one_or_none()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "طلب الإجازة غير موجود")
    if row.status != "pending":  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_409_CONFLICT, f"لا يمكن الموافقة: حالة الطلب «{row.status}»")  # type: ignore[union-attr]
    company_id = db.info["company_id"]

    # مسار الموافقات متعدد المستويات: إن وُجد مسار للإجازات يمشي الطلب مستوى بمستوى.
    chain = (
        db.query(models.HrApprovalChain)
        .filter(models.HrApprovalChain.company_id == company_id, models.HrApprovalChain.entity_type == "leave")
        .order_by(models.HrApprovalChain.level)
        .all()
    )
    if chain:
        next_level = int(row.approval_level or 0) + 1  # type: ignore[union-attr]
        entry = next((c for c in chain if c.level == next_level), None)
        if entry is not None:
            authorized = (
                user.is_platform_admin
                or user_role(user) == "admin"
                or (entry.approver_user_id == user.id)
                or (entry.approver_role is not None and user_role(user) == entry.approver_role)
            )
            if not authorized:
                required_name = entry.approver.username if entry.approver else (entry.approver_role or "—")
                raise HTTPException(
                    status.HTTP_403_FORBIDDEN,
                    f"المستوى {next_level} من مسار الموافقات يتطلب موافقة: {required_name}",
                )
            db.add(models.HrApprovalStep(
                company_id=company_id, entity_type="leave", entity_id=row.id,
                level=next_level, approver_user_id=user.id, decision="approved", notes=payload.decision_note,
            ))
            if any(c.level > next_level for c in chain):
                # ليس آخر مستوى — يبقى قيد الموافقة على المستوى التالي
                row.approval_level = next_level  # type: ignore[assignment]
                audit(db, user, "update", "hr_leave_request", row, f"موافقة المستوى {next_level}/{len(chain)} — بانتظار المستوى التالي")
                db.commit()
                db.refresh(row)
                return _decided_leave_request_out(row)
            # آخر مستوى: استكمال الاعتماد النهائي
            row.approval_level = next_level  # type: ignore[assignment]

    leave_type = db.get(models.HrLeaveType, row.leave_type_id)  # type: ignore[arg-type]
    balance = _ensure_leave_balance(db, company_id, row.employee, leave_type, row.from_date.year)  # type: ignore[arg-type]
    if balance.remaining_days < row.days:  # type: ignore[operator]
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"الرصيد لا يكفي: المتبقي {balance.remaining_days} يوم والطلب {row.days} يوم — عدّل الرصيد أو ارفض الطلب",
        )
    _check_leave_overlap(db, company_id, row.employee_id, row.from_date, row.to_date, exclude_request_id=row.id)  # type: ignore[arg-type]
    balance.used_days = (Decimal(balance.used_days or 0) + Decimal(row.days)).quantize(Decimal("0.1"))  # type: ignore[operator]
    row.status = "approved"  # type: ignore[assignment]
    row.decision_note = payload.decision_note  # type: ignore[assignment]
    row.decided_by = user.id
    row.decided_at = func.now()
    audit(db, user, "update", "hr_leave_request", row, f"موافقة · {row.days} يوم · رصيد بعد: {balance.remaining_days}")
    db.commit()
    db.refresh(row)
    return _decided_leave_request_out(row)


@router.post("/leave-requests/{request_id}/reject", response_model=schemas.HrLeaveRequestOut)
def reject_leave_request(request_id: int, payload: schemas.HrLeaveDecision, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = (
        db.query(models.HrLeaveRequest)
        .filter(models.HrLeaveRequest.company_id == db.info["company_id"], models.HrLeaveRequest.id == request_id)
        .one_or_none()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "طلب الإجازة غير موجود")
    if row.status != "pending":  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_409_CONFLICT, f"لا يمكن الرفض: حالة الطلب «{row.status}»")  # type: ignore[union-attr]
    db.add(models.HrApprovalStep(
        company_id=db.info["company_id"], entity_type="leave", entity_id=row.id,
        level=int(row.approval_level or 0) + 1, approver_user_id=user.id, decision="rejected", notes=payload.decision_note,
    ))
    row.status = "rejected"  # type: ignore[assignment]
    row.decision_note = payload.decision_note  # type: ignore[assignment]
    row.decided_by = user.id
    row.decided_at = func.now()
    audit(db, user, "update", "hr_leave_request", row, "رفض الطلب")
    db.commit()
    db.refresh(row)
    return _decided_leave_request_out(row)


@router.post("/leave-requests/{request_id}/cancel", response_model=schemas.HrLeaveRequestOut)
def cancel_leave_request(request_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = (
        db.query(models.HrLeaveRequest)
        .filter(models.HrLeaveRequest.company_id == db.info["company_id"], models.HrLeaveRequest.id == request_id)
        .one_or_none()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "طلب الإجازة غير موجود")
    if row.status not in ("pending", "approved"):  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_409_CONFLICT, f"لا يمكن الإلغاء: حالة الطلب «{row.status}»")  # type: ignore[union-attr]
    if row.status == "approved":  # type: ignore[union-attr]
        # إلغاء إجازة معتمدة يعيد أيامها للرصيد
        balance = _ensure_leave_balance(db, db.info["company_id"], row.employee, db.get(models.HrLeaveType, row.leave_type_id), row.from_date.year)  # type: ignore[arg-type]
        balance.used_days = max(Decimal("0"), Decimal(balance.used_days or 0) - Decimal(row.days)).quantize(Decimal("0.1"))  # type: ignore[operator]
    row.status = "cancelled"  # type: ignore[assignment]
    row.decided_by = user.id
    row.decided_at = func.now()
    audit(db, user, "update", "hr_leave_request", row, "إلغاء الطلب")
    db.commit()
    db.refresh(row)
    return _decided_leave_request_out(row)
