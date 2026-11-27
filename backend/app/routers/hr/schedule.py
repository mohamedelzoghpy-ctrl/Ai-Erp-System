"""HR — الورديات والحضور والإجازات الرسمية (مقسّم من hr.py الأحادي — تدقيق 2026-11-18)."""

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from ... import models, schemas
from ...audit import audit
from ...database import get_db
from ...deps import get_current_user, require_manager
from ...pagination import paginate
from .common import _attendance_metrics_for, _employee_or_404, _hhmm_minutes

router = APIRouter(prefix="/hr", tags=["hr"])


# ------------------------------------------------------------------ shifts

@router.get("/shifts", response_model=List[schemas.HrShiftOut])
def list_shifts(
    active_only: bool = False,
    response: Response = None,  # type: ignore[assignment]
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    q = db.query(models.HrShift).filter(models.HrShift.company_id == db.info["company_id"])
    if active_only:
        q = q.filter(models.HrShift.is_active.is_(True))
    rows = q.order_by(models.HrShift.name).all()
    response.headers["X-Total-Count"] = str(len(rows))
    return rows


@router.post("/shifts", response_model=schemas.HrShiftOut, status_code=status.HTTP_201_CREATED)
def create_shift(payload: schemas.HrShiftCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    company_id = db.info["company_id"]
    name = payload.name.strip()
    if db.query(models.HrShift).filter(models.HrShift.company_id == company_id, models.HrShift.name == name).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "اسم الوردية مستخدم بالفعل")
    row = models.HrShift(
        company_id=company_id,
        name=name,
        start_time=payload.start_time,
        end_time=payload.end_time,
        grace_minutes=payload.grace_minutes,
        cross_midnight=payload.cross_midnight or _hhmm_minutes(payload.end_time) <= _hhmm_minutes(payload.start_time),
        is_active=payload.is_active,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    audit(db, user, "create", "hr_shift", row, f"{row.name} · {row.start_time}-{row.end_time}")
    return row


@router.patch("/shifts/{shift_id}", response_model=schemas.HrShiftOut)
def update_shift(shift_id: int, payload: schemas.HrShiftUpdate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = db.query(models.HrShift).filter(models.HrShift.company_id == db.info["company_id"], models.HrShift.id == shift_id).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الوردية غير موجودة")
    data = payload.model_dump(exclude_unset=True)
    name = (data.get("name") or row.name).strip()
    if (
        db.query(models.HrShift)
        .filter(models.HrShift.company_id == db.info["company_id"], models.HrShift.id != shift_id, models.HrShift.name == name)
        .first()
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "اسم الوردية مستخدم بالفعل")
    row.name = name
    row.start_time = data.get("start_time") or row.start_time
    row.end_time = data.get("end_time") or row.end_time
    row.grace_minutes = data.get("grace_minutes", row.grace_minutes)
    row.is_active = data.get("is_active", row.is_active)
    row.cross_midnight = data.get("cross_midnight") or _hhmm_minutes(row.end_time) <= _hhmm_minutes(row.start_time)
    audit(db, user, "update", "hr_shift", row, row.name)
    db.commit()
    db.refresh(row)
    return row


@router.delete("/shifts/{shift_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_shift(shift_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = db.query(models.HrShift).filter(models.HrShift.company_id == db.info["company_id"], models.HrShift.id == shift_id).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الوردية غير موجودة")
    if db.query(models.HrShiftAssignment).filter(models.HrShiftAssignment.shift_id == row.id).count():
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن الحذف: الوردية مسندة لموظفين — أوقف تفعيلها بدلًا من ذلك")
    audit(db, user, "delete", "hr_shift", row.id, row.name)
    db.delete(row)
    db.commit()


@router.get("/shift-assignments", response_model=List[schemas.HrShiftAssignmentOut])
def list_shift_assignments(db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    return (
        db.query(models.HrShiftAssignment)
        .filter(models.HrShiftAssignment.company_id == db.info["company_id"])
        .order_by(models.HrShiftAssignment.id)
        .all()
    )


@router.post("/shift-assignments", response_model=List[schemas.HrShiftAssignmentOut], status_code=status.HTTP_201_CREATED)
def assign_shift(payload: schemas.HrShiftAssignmentSet, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    """إسناد وردية لموظف (تستبدل الموجودة) أو إزالتها بتمرير shift_id=null."""
    company_id = db.info["company_id"]
    emp = _employee_or_404(db, payload.employee_id)
    existing = (
        db.query(models.HrShiftAssignment)
        .filter(models.HrShiftAssignment.company_id == company_id, models.HrShiftAssignment.employee_id == emp.id)
        .all()
    )
    for row in existing:
        db.delete(row)
    created: List[models.HrShiftAssignment] = []
    if payload.shift_id is not None:
        shift = db.get(models.HrShift, payload.shift_id)
        if shift is None or shift.company_id != company_id or not shift.is_active:  # type: ignore[union-attr]
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الوردية غير موجودة أو غير مفعلة في هذه الشركة")
        row = models.HrShiftAssignment(company_id=company_id, employee_id=emp.id, shift_id=shift.id, created_by=user.id)
        db.add(row)
        created.append(row)
    audit(db, user, "update", "hr_shift_assignment", emp, f"{emp.code} · وردية: {shift.name if payload.shift_id is not None else 'بدون'}")
    db.commit()
    for row in created:
        db.refresh(row)
    return created or db.query(models.HrShiftAssignment).filter(models.HrShiftAssignment.employee_id == emp.id).all()


# ------------------------------------------------------------------ attendance

@router.get("/attendance", response_model=List[schemas.HrAttendanceOut])
def list_attendance(
    response: Response,
    employee_id: Optional[int] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    attendance_status: Optional[str] = None,
    work_date: Optional[date] = None,
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    q = db.query(models.HrAttendance).filter(models.HrAttendance.company_id == db.info["company_id"])
    if employee_id:
        q = q.filter(models.HrAttendance.employee_id == employee_id)
    if work_date:
        q = q.filter(models.HrAttendance.work_date == work_date)
    if date_from:
        q = q.filter(models.HrAttendance.work_date >= date_from)
    if date_to:
        q = q.filter(models.HrAttendance.work_date <= date_to)
    if attendance_status:
        q = q.filter(models.HrAttendance.status == attendance_status)
    rows = paginate(q, response, skip, limit, models.HrAttendance.work_date.desc(), models.HrAttendance.id.desc())
    return rows


@router.post("/attendance", response_model=schemas.HrAttendanceOut, status_code=status.HTTP_201_CREATED)
def create_attendance(payload: schemas.HrAttendanceCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    company_id = db.info["company_id"]
    emp = db.get(models.HrEmployee, payload.employee_id)
    if emp is None or emp.company_id != company_id:  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الموظف غير موجود في هذه الشركة")
    if payload.status in ("present", "late") and not payload.check_in:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الحضور يتطلب وقت دخول — أو سجّل الحالة «غياب»")
    if payload.check_in and payload.check_out and payload.check_out < payload.check_in:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "وقت الخروج يجب أن يكون بعد الدخول (للورديات الليلية استخدم وردية بعبور منتصف الليل)")
    if db.query(models.HrAttendance).filter(
        models.HrAttendance.company_id == company_id,
        models.HrAttendance.employee_id == payload.employee_id,
        models.HrAttendance.work_date == payload.work_date,
    ).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "يوجد سجل حضور لهذا الموظف في نفس اليوم — استخدم التعديل")
    late, overtime = _attendance_metrics_for(db, company_id, payload.employee_id, payload.status, payload.check_in, payload.check_out)
    row = models.HrAttendance(
        company_id=company_id,
        employee_id=payload.employee_id,
        work_date=payload.work_date,
        status=payload.status,
        check_in=payload.check_in,
        check_out=payload.check_out,
        late_minutes=late,
        overtime_minutes=overtime,
        overtime_type=payload.overtime_type or "day",
        overtime_approved=payload.overtime_approved,
        notes=payload.notes,
        created_by=user.id,
    )
    db.add(row)
    audit(
        db, user, "create", "hr_attendance", row,
        f"{emp.code} · {payload.work_date} · {row.status}" + (f" · تأخير {late}د" if late else "") + (f" · إضافي {overtime}د" if overtime else ""),
    )
    db.commit()
    db.refresh(row)
    return row


@router.patch("/attendance/{attendance_id}", response_model=schemas.HrAttendanceOut)
def update_attendance(attendance_id: int, payload: schemas.HrAttendanceUpdate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = (
        db.query(models.HrAttendance)
        .filter(models.HrAttendance.company_id == db.info["company_id"], models.HrAttendance.id == attendance_id)
        .one_or_none()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "سجل الحضور غير موجود")
    data = payload.model_dump(exclude_unset=True)
    row.status = data.get("status", row.status)  # type: ignore[assignment]
    row.check_in = data.get("check_in") or row.check_in  # type: ignore[assignment]
    row.check_out = data.get("check_out") or row.check_out  # type: ignore[assignment]
    row.notes = data.get("notes", row.notes)
    if "overtime_type" in data:
        row.overtime_type = data["overtime_type"]  # type: ignore[assignment]
    if "overtime_approved" in data:
        row.overtime_approved = data["overtime_approved"]  # type: ignore[assignment]
    late, overtime = _attendance_metrics_for(db, db.info["company_id"], row.employee_id, row.status, row.check_in, row.check_out)  # type: ignore[arg-type]
    row.late_minutes = late  # type: ignore[assignment]
    row.overtime_minutes = overtime  # type: ignore[assignment]
    audit(db, user, "update", "hr_attendance", row, f"تعديل حضور · {row.status} · تأخير {late}د · إضافي {overtime}د")
    db.commit()
    db.refresh(row)
    return row


@router.delete("/attendance/{attendance_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_attendance(attendance_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = (
        db.query(models.HrAttendance)
        .filter(models.HrAttendance.company_id == db.info["company_id"], models.HrAttendance.id == attendance_id)
        .one_or_none()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "سجل الحضور غير موجود")
    audit(db, user, "delete", "hr_attendance", attendance_id, f"حذف سجل {row.work_date}")  # type: ignore[union-attr]
    db.delete(row)
    db.commit()


# ------------------------------------------------------------------ holidays

@router.get("/holidays", response_model=List[schemas.HrHolidayOut])
def list_holidays(
    year: Optional[int] = None,
    response: Response = None,  # type: ignore[assignment]
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    q = db.query(models.HrHoliday).filter(models.HrHoliday.company_id == db.info["company_id"])
    if year:
        q = q.filter(func.extract("year", models.HrHoliday.holiday_date) == year)
    rows = q.order_by(models.HrHoliday.holiday_date).all()
    response.headers["X-Total-Count"] = str(len(rows))
    return rows


@router.post("/holidays", response_model=schemas.HrHolidayOut, status_code=status.HTTP_201_CREATED)
def create_holiday(payload: schemas.HrHolidayCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    company_id = db.info["company_id"]
    if db.query(models.HrHoliday).filter(models.HrHoliday.company_id == company_id, models.HrHoliday.holiday_date == payload.holiday_date).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "توجد عطلة مسجلة في نفس التاريخ")
    row = models.HrHoliday(company_id=company_id, name=payload.name.strip(), holiday_date=payload.holiday_date, notes=payload.notes)
    db.add(row)
    db.commit()
    db.refresh(row)
    audit(db, user, "create", "hr_holiday", row, f"{row.name} · {row.holiday_date}")
    return row


@router.delete("/holidays/{holiday_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_holiday(holiday_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = db.query(models.HrHoliday).filter(models.HrHoliday.company_id == db.info["company_id"], models.HrHoliday.id == holiday_id).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "العطلة غير موجودة")
    audit(db, user, "delete", "hr_holiday", holiday_id, f"{row.name} · {row.holiday_date}")  # type: ignore[union-attr]
    db.delete(row)
    db.commit()
