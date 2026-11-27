"""HR — الخدمة الذاتية للموظف (S5) + مطالبات تصحيح الحضور (مقسّم من hr.py الأحادي — تدقيق 2026-11-18)."""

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
from .common import (
    _attendance_metrics_for,
    _check_leave_overlap,
    _correction_or_404,
    _employee_for_user,
    _ensure_leave_balance,
    _leave_days,
)

router = APIRouter(prefix="/hr", tags=["hr"])


@router.get("/me", response_model=schemas.HrMeEmployeeOut)
def me_profile(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    emp = _employee_for_user(db, user)
    return emp


@router.get("/me/leave-balances", response_model=List[schemas.HrLeaveBalanceOut])
def me_leave_balances(year: Optional[int] = None, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    emp = _employee_for_user(db, user)
    balance_year = year or date.today().year
    leave_types = (
        db.query(models.HrLeaveType)
        .filter(models.HrLeaveType.company_id == db.info["company_id"], models.HrLeaveType.is_active.is_(True))
        .all()
    )
    for lt_model in leave_types:
        _ensure_leave_balance(db, db.info["company_id"], emp, lt_model, balance_year)
    db.commit()
    return (
        db.query(models.HrLeaveBalance)
        .filter(
            models.HrLeaveBalance.company_id == db.info["company_id"],
            models.HrLeaveBalance.employee_id == emp.id,
            models.HrLeaveBalance.year == balance_year,
        )
        .all()
    )


@router.get("/me/attendance", response_model=List[schemas.HrAttendanceOut])
def me_attendance(
    response: Response,
    year: Optional[int] = None,
    month: Optional[int] = None,
    skip: int = 0,
    limit: int = 60,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    emp = _employee_for_user(db, user)
    q = db.query(models.HrAttendance).filter(
        models.HrAttendance.company_id == db.info["company_id"],
        models.HrAttendance.employee_id == emp.id,
    )
    if year:
        q = q.filter(func.extract("year", models.HrAttendance.work_date) == year)
    if month:
        q = q.filter(func.extract("month", models.HrAttendance.work_date) == month)
    return paginate(q, response, skip, limit, models.HrAttendance.work_date.desc(), models.HrAttendance.id.desc())


@router.get("/me/leave-requests", response_model=List[schemas.HrLeaveRequestOut])
def me_leave_requests(
    response: Response,
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    emp = _employee_for_user(db, user)
    q = db.query(models.HrLeaveRequest).filter(
        models.HrLeaveRequest.company_id == db.info["company_id"],
        models.HrLeaveRequest.employee_id == emp.id,
    )
    return paginate(q, response, skip, limit, models.HrLeaveRequest.id.desc())


@router.post("/me/leave-requests", response_model=schemas.HrLeaveRequestOut, status_code=status.HTTP_201_CREATED)
def me_create_leave_request(payload: schemas.HrMeLeaveRequestCreate, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """الموظف يطلب إجازة لنفسه — تدخل منظومة الموافقات المديرية نفسها (pending)."""
    emp = _employee_for_user(db, user)
    company_id = db.info["company_id"]
    lt_model = db.get(models.HrLeaveType, payload.leave_type_id)
    if lt_model is None or lt_model.company_id != company_id or not lt_model.is_active:  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "نوع الإجازة غير موجود أو غير مفعّل في هذه الشركة")
    if payload.to_date < payload.from_date:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "تاريخ النهاية يجب أن يكون بعد تاريخ البداية")
    if payload.from_date < emp.hire_date:  # type: ignore[operator]
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "لا يمكن طلب إجازة قبل تاريخ مباشرة العمل")
    _check_leave_overlap(db, company_id, emp.id, payload.from_date, payload.to_date)
    row = models.HrLeaveRequest(
        company_id=company_id,
        employee_id=emp.id,
        leave_type_id=payload.leave_type_id,
        from_date=payload.from_date,
        to_date=payload.to_date,
        days=_leave_days(payload.from_date, payload.to_date),
        reason=payload.reason,
        created_by=user.id,
    )
    db.add(row)
    audit(db, user, "create", "hr_leave_request", row, f"طلب ذاتي · {emp.code} · {lt_model.name} · {row.days} يوم")
    db.commit()
    db.refresh(row)
    return row


@router.get("/me/payslips", response_model=List[schemas.HrMePayslipOut])
def me_payslips(
    response: Response,
    skip: int = 0,
    limit: int = 24,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    emp = _employee_for_user(db, user)
    q = (
        db.query(models.HrPayslip, models.HrPayrollRun)
        .join(models.HrPayrollRun, models.HrPayslip.run_id == models.HrPayrollRun.id)
        .filter(models.HrPayslip.company_id == db.info["company_id"], models.HrPayslip.employee_id == emp.id)
    )
    rows = paginate(
        q, response, skip, limit,
        models.HrPayrollRun.year.desc(), models.HrPayrollRun.month.desc(), models.HrPayrollRun.id.desc(),
    )
    out: List[schemas.HrMePayslipOut] = []
    for slip, run in rows:  # rows = قائمة أزواج عند دالة paginate
        out.append(schemas.HrMePayslipOut(
            id=slip.id,
            run_id=run.id,
            year=run.year,
            month=run.month,
            run_status=run.status,
            base_salary=slip.base_salary,
            total_earnings=slip.total_earnings,
            total_deductions=slip.total_deductions,
            net_pay=slip.net_pay,
        ))
    return out


@router.get("/me/attendance-corrections", response_model=List[schemas.HrAttendanceCorrectionOut])
def me_attendance_corrections(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    emp = _employee_for_user(db, user)
    return (
        db.query(models.HrAttendanceCorrection)
        .filter(models.HrAttendanceCorrection.company_id == db.info["company_id"], models.HrAttendanceCorrection.employee_id == emp.id)
        .order_by(models.HrAttendanceCorrection.work_date.desc(), models.HrAttendanceCorrection.id.desc())
        .all()
    )


@router.post("/me/attendance-corrections", response_model=schemas.HrAttendanceCorrectionOut, status_code=status.HTTP_201_CREATED)
def me_create_attendance_correction(payload: schemas.HrAttendanceCorrectionCreate, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    emp = _employee_for_user(db, user)
    company_id = db.info["company_id"]
    if payload.work_date > date.today():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "لا يمكن طلب تصحيح ليوم مستقبلي")
    if not payload.requested_check_in and not payload.requested_check_out:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "أدخل وقت دخول أو وقت خروج للتصحيح")
    if (
        payload.requested_check_in and payload.requested_check_out
        and payload.requested_check_out < payload.requested_check_in
    ):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "وقت الخروج يجب أن يكون بعد الدخول")
    existing = (
        db.query(models.HrAttendanceCorrection)
        .filter(
            models.HrAttendanceCorrection.company_id == company_id,
            models.HrAttendanceCorrection.employee_id == emp.id,
            models.HrAttendanceCorrection.work_date == payload.work_date,
        )
        .one_or_none()
    )
    if existing:
        if existing.status == "pending":
            raise HTTPException(status.HTTP_409_CONFLICT, "لديك طلب تصحيح معلّق لنفس اليوم")
        raise HTTPException(status.HTTP_409_CONFLICT, "اعتُمِد/رُفِض طلب لتصحيح هذا اليوم — اطلب تصحيح بيانات الحضور من إدارة HR")
    row = models.HrAttendanceCorrection(
        company_id=company_id,
        employee_id=emp.id,
        work_date=payload.work_date,
        requested_check_in=payload.requested_check_in,
        requested_check_out=payload.requested_check_out,
        reason=payload.reason.strip(),
        created_by=user.id,
    )
    db.add(row)
    audit(db, user, "create", "hr_attendance_correction", row, f"طلب ذاتي · {emp.code} · {row.work_date}")
    db.commit()
    db.refresh(row)
    return row


# ------------------------------------------------------------------ إدارة مطالبات التصحيح (للمدير)

@router.get("/attendance-corrections", response_model=List[schemas.HrAttendanceCorrectionOut])
def list_attendance_corrections(
    response: Response,
    correction_status: Optional[str] = None,
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    _: models.User = Depends(require_manager),
):
    q = db.query(models.HrAttendanceCorrection).filter(models.HrAttendanceCorrection.company_id == db.info["company_id"])
    if correction_status:
        q = q.filter(models.HrAttendanceCorrection.status == correction_status)
    return paginate(q, response, skip, limit, models.HrAttendanceCorrection.id.desc())


@router.post("/attendance-corrections/{correction_id}/approve", response_model=schemas.HrAttendanceCorrectionOut)
def approve_attendance_correction(correction_id: int, payload: schemas.HrCorrectionDecision, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = _correction_or_404(db, correction_id)
    if row.status != "pending":  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_409_CONFLICT, f"لا يمكن الموافقة: حالة الطلب «{row.status}»")  # type: ignore[union-attr]
    # تطبيق التصحيح: تعديل سجل الحضور إن وجد وإلا إنشاؤه (الحالة حاضرة)
    company_id = db.info["company_id"]
    slip = (
        db.query(models.HrAttendance)
        .filter(
            models.HrAttendance.company_id == company_id,
            models.HrAttendance.employee_id == row.employee_id,
            models.HrAttendance.work_date == row.work_date,
        )
        .one_or_none()
    )
    if slip is None:
        slip = models.HrAttendance(
            company_id=company_id,
            employee_id=row.employee_id,
            work_date=row.work_date,
            status="present",
            check_in=row.requested_check_in,
            check_out=row.requested_check_out,
            source="manual",
            created_by=user.id,
        )
        db.add(slip)
        db.flush()
    else:
        if row.requested_check_in:  # type: ignore[union-attr]
            slip.check_in = row.requested_check_in  # type: ignore[assignment]
        if row.requested_check_out:  # type: ignore[union-attr]
            slip.check_out = row.requested_check_out  # type: ignore[assignment]
    if slip.status in ("absent", "excused") and slip.check_in:
        slip.status = "present"
    late, overtime = _attendance_metrics_for(db, company_id, row.employee_id, slip.status, slip.check_in, slip.check_out)  # type: ignore[arg-type]
    slip.late_minutes = late  # type: ignore[assignment]
    slip.overtime_minutes = overtime  # type: ignore[assignment]
    row.status = "approved"  # type: ignore[assignment]
    row.decision_note = payload.decision_note  # type: ignore[assignment]
    row.decided_by = user.id
    row.decided_at = func.now()
    row.applied_attendance_id = slip.id  # type: ignore
    audit(db, user, "approve", "hr_attendance_correction", row, f"موافقة تصحيح · {row.employee_code} · {row.work_date}")  # type: ignore[arg-type]
    db.commit()
    db.refresh(row)
    return row


@router.post("/attendance-corrections/{correction_id}/reject", response_model=schemas.HrAttendanceCorrectionOut)
def reject_attendance_correction(correction_id: int, payload: schemas.HrCorrectionDecision, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = _correction_or_404(db, correction_id)
    if row.status != "pending":  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_409_CONFLICT, f"لا يمكن الرفض: حالة الطلب «{row.status}»")  # type: ignore[union-attr]
    row.status = "rejected"  # type: ignore[assignment]
    row.decision_note = payload.decision_note  # type: ignore[assignment]
    row.decided_by = user.id
    row.decided_at = func.now()
    audit(db, user, "reject", "hr_attendance_correction", row, "رفض تصحيح")  # type: ignore[arg-type]
    db.commit()
    db.refresh(row)
    return row
