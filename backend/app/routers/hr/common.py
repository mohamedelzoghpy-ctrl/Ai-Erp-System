"""مساعدات HR المشتركة بين وحدات الحزمة — مستخرجة حرفيًا من hr.py الأحادي (تدقيق 2026-11-18).

تقسيم الملف الأحادي إلى حزمة وحدات (masterdata/employees/schedule/leaves/payroll/
biometric/approvals/selfservice/talent) — هذا الملف يضم كل المساعدات العابرة للأقسام،
وكل وحدة تستوردها بـ `from .common import *` (تُصدَّر عبر __all__ أدناه).
"""

from datetime import date, timedelta
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from ... import models, schemas
from ...audit import audit
from ...codegen import unique_code
from ...database import get_db
from ...deps import get_current_user, require_manager, require_permission_or_role, user_role
from ...pagination import paginate
from ...permissions import apply_field_masks

__all__ = [
    "_MAX_FILE_BYTES",
    "_ALLOWED_DOC_MIMES",
    "_role",
    "_is_manager",
    "_employee_out",
    "_detail_out",
    "_document_out",
    "_validate_fk",
    "_employee_or_404",
    "_validate_user_link",
    "_employee_for_user",
    "_company_lookup",
    "_national_id_taken",
    "_snapshot_move",
    "_auto_move",
    "_hhmm_minutes",
    "_compute_attendance_metrics",
    "_leave_days",
    "_ensure_leave_balance",
    "_attendance_metrics_for",
    "_check_leave_overlap",
    "_decided_leave_request_out",
    "_PAYROLL_PAYABLE_CODE",
    "_PAYROLL_ACCRUED_CODE",
    "_month_bounds",
    "_employee_base_salary",
    "_component_value",
    "_overlap_days",
    "_advance_installment_due",
    "_generate_payslip",
    "_recompute_run_totals",
    "_regenerate_run",
    "_EOSB_FIRST5_DAYS_PER_YEAR",
    "_EOSB_AFTER5_DAYS_PER_YEAR",
    "_eosb_days_and_service",
    "_correction_or_404",
    "_STAGE_ORDER",
    "_posting_or_404",
    "_applicant_or_404",
]

_MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 ميجابايت
_ALLOWED_DOC_MIMES = {
    "application/pdf",
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-powerpoint",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "text/plain",
}


def _role(user: models.User) -> str:
    return user_role(user)


def _is_manager(user: models.User) -> bool:
    return _role(user) in ("admin", "manager")


def _employee_out(db: Session, emp: models.HrEmployee) -> schemas.HrEmployeeOut:
    out = schemas.HrEmployeeOut.model_validate(emp)
    out.contracts_count = db.query(models.HrContract).filter(models.HrContract.employee_id == emp.id).count()
    apply_field_masks("HrEmployee", out)
    return out


def _detail_out(emp: models.HrEmployee) -> schemas.HrEmployeeDetailOut:
    out = schemas.HrEmployeeDetailOut.model_validate(emp)
    apply_field_masks("HrEmployee", out)
    return out


def _document_out(doc: models.HrDocument) -> schemas.HrDocumentOut:
    out = schemas.HrDocumentOut.model_validate(doc)
    out.has_file = doc.file_blob is not None
    return out


def _validate_fk(db: Session, company_id: int, payload_field: Optional[int], model, label: str) -> Optional[int]:
    """يتحقق أن الكيان المُشار إليه تابع لنفس الشركة (أو является None)."""
    if payload_field is None:
        return None
    row = db.get(model, payload_field)
    if row is None or getattr(row, "company_id", None) != company_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{label} غير موجود في هذه الشركة")
    return payload_field


def _employee_or_404(db: Session, employee_id: int) -> models.HrEmployee:
    emp = (
        db.query(models.HrEmployee)
        .filter(models.HrEmployee.company_id == db.info["company_id"], models.HrEmployee.id == employee_id)
        .one_or_none()
    )
    if emp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الموظف غير موجود")
    return emp


def _validate_user_link(db: Session, company_id: int, user_id: Optional[int], exclude_id: Optional[int] = None) -> None:
    """ربط حساب دخول بملف موظف: الحساب موجود في نفس الشركة وغير مرتبط بموظف آخر."""
    if user_id is None:
        return
    link_user = db.get(models.User, user_id)
    if link_user is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "حساب الدخول غير موجود")
    member = (
        db.query(models.UserCompanyMembership)
        .filter(models.UserCompanyMembership.user_id == user_id, models.UserCompanyMembership.company_id == company_id)
        .first()
    )
    if member is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "حساب الدخول لا ينتمي إلى هذه الشركة")
    taken = (
        db.query(models.HrEmployee)
        .filter(
            models.HrEmployee.company_id == company_id,
            models.HrEmployee.user_id == user_id,
            models.HrEmployee.id != (exclude_id or -1),
        )
        .first()
    )
    if taken:
        raise HTTPException(status.HTTP_409_CONFLICT, "حساب الدخول مرتبط بموظف آخر في هذه الشركة")


def _employee_for_user(db: Session, user: models.User) -> models.HrEmployee:
    """ملف الموظف المرتبط بحساب الدخول (ESS) — 404 إن لم يكن مرتبطاً."""
    emp = (
        db.query(models.HrEmployee)
        .filter(models.HrEmployee.company_id == db.info["company_id"], models.HrEmployee.user_id == user.id)
        .one_or_none()
    )
    if emp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "حسابك غير مرتبط بملف موظف — راجع إدارة الموارد البشرية")
    return emp


def _company_lookup(db: Session, company_id: int, model, name: str):
    return db.query(model).filter(model.company_id == company_id).order_by(model.name, model.id).all()


def _national_id_taken(db: Session, company_id: int, national_id: Optional[str], exclude_id: Optional[int] = None) -> bool:
    if not national_id:
        return False
    q = db.query(models.HrEmployee).filter(
        models.HrEmployee.company_id == company_id,
        models.HrEmployee.national_id == national_id,
    )
    if exclude_id:
        q = q.filter(models.HrEmployee.id != exclude_id)
    return q.first() is not None


def _snapshot_move(
    db: Session,
    emp: models.HrEmployee,
    payload: schemas.HrEmployeeMoveCreate,
    user: models.User,
    from_snapshot: Optional[dict] = None,
) -> models.HrEmployeeMove:
    """تسجيل تحرك وظيفي وتطبيق أثره على ملف الموظف في نفس العملية.

    `from_snapshot` اختياري: قيم الحالة «قبل التعديل» للحقول (department_id،
    job_title_id، basic_salary) — يُستخدم في التعديل المباشر حيث تغيّرت القيم على
    الكائن مسبقًا في هذه الجلسة.
    """
    company_id = db.info["company_id"]
    effective = payload.effective_date or date.today()
    to_department_id = _validate_fk(db, company_id, payload.to_department_id, models.Department, "الإدارة")
    to_job_title_id = _validate_fk(db, company_id, payload.to_job_title_id, models.HrJobTitle, "المسمى الوظيفي")
    move = models.HrEmployeeMove(
        company_id=company_id,
        employee_id=emp.id,
        move_type=payload.move_type,
        effective_date=effective,
        from_department_id=(from_snapshot or {}).get("department_id", emp.department_id),
        to_department_id=to_department_id,
        from_job_title_id=(from_snapshot or {}).get("job_title_id", emp.job_title_id),
        to_job_title_id=to_job_title_id,
        from_salary=(from_snapshot or {}).get("basic_salary", emp.basic_salary),
        to_salary=payload.to_salary,
        reason=payload.reason,
        created_by=user.id,
    )
    applied: List[str] = []
    if payload.move_type == "termination":
        emp.status = "terminated"  # type: ignore[assignment]
        emp.terminated_at = effective  # type: ignore[assignment]
        emp.is_active = False  # type: ignore[assignment]
        applied.append("الحالة: منتهي الخدمة")
    elif payload.new_status:
        emp.status = payload.new_status  # type: ignore[assignment]
        applied.append(f"الحالة: {payload.new_status}")
    if to_department_id is not None:
        emp.department_id = to_department_id  # type: ignore[assignment]
        applied.append("الإدارة")
    if to_job_title_id is not None:
        emp.job_title_id = to_job_title_id  # type: ignore[assignment]
        applied.append("المسمى الوظيفي")
    if payload.to_salary is not None:
        emp.basic_salary = payload.to_salary  # type: ignore[assignment]
        applied.append("الراتب")
    db.add(move)
    db.flush()
    audit(db, user, "create", "hr_move", move, f"{emp.code} · {payload.move_type} · " + ("، ".join(applied) or payload.reason or ""))
    return move


def _auto_move(db: Session, emp: models.HrEmployee, before: dict, user: models.User) -> None:
    """سجل تلقائي للتحركات عند تعديل ملف الموظف مباشرة (يحفظ التاريخية كاملة)."""
    changed = any(
        before.get(f) != getattr(emp, f)
        for f in ("department_id", "job_title_id", "basic_salary", "status")
    )
    if not changed:
        return
    if before["status"] != "terminated" and emp.status == "terminated":  # type: ignore[union-attr]
        move_type = "termination"
    elif before["status"] != emp.status:  # type: ignore[union-attr]
        move_type = "status_change"
    elif before["department_id"] != emp.department_id or before["job_title_id"] != emp.job_title_id:  # type: ignore[union-attr]
        move_type = "transfer"
    else:
        move_type = "salary_change"
    move = schemas.HrEmployeeMoveCreate(
        move_type=move_type,  # type: ignore[arg-type]
        to_department_id=emp.department_id,
        to_job_title_id=emp.job_title_id,
        to_salary=emp.basic_salary,
        new_status=emp.status,  # type: ignore[arg-type]
        reason="تعديل مباشر لملف الموظف",
    )
    move.effective_date = date.today()
    _snapshot_move(db, emp, move, user, from_snapshot=before)


def _hhmm_minutes(value: str) -> int:
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def _compute_attendance_metrics(
    shift: Optional[models.HrShift],
    status: str,
    check_in: Optional[str],
    check_out: Optional[str],
) -> tuple[int, int]:
    """يحسب (late_minutes, overtime_minutes) من الوردية المسندة للموظف إن وُجدت."""
    if status in ("absent", "excused") or not check_in or not shift or not check_out:
        return 0, 0
    start = _hhmm_minutes(shift.start_time)
    end = _hhmm_minutes(shift.end_time)
    cin = _hhmm_minutes(check_in)
    cout = _hhmm_minutes(check_out)
    if shift.cross_midnight:
        if cout <= cin:  # نهاية الوردية تقع بعد منتصف الليل
            cout += 1440
        if cin < start:  # دخول بعد منتصف الليل (الوردية بدأت البارحة)
            cin += 1440
        shift_length = (end - start) if end > start else (end - start + 1440)
        expected_end = start + shift_length
    else:
        expected_end = end
    late = max(0, cin - start - shift.grace_minutes)
    overtime = max(0, cout - expected_end)
    return late, overtime


def _leave_days(from_date: date, to_date: date) -> Decimal:
    return Decimal((to_date - from_date).days + 1).quantize(Decimal("0.1"))


def _ensure_leave_balance(
    db: Session,
    company_id: int,
    emp: models.HrEmployee,
    leave_type: models.HrLeaveType,
    year: int,
) -> models.HrLeaveBalance:
    balance = (
        db.query(models.HrLeaveBalance)
        .filter(
            models.HrLeaveBalance.company_id == company_id,
            models.HrLeaveBalance.employee_id == emp.id,
            models.HrLeaveBalance.leave_type_id == leave_type.id,
            models.HrLeaveBalance.year == year,
        )
        .one_or_none()
    )
    if balance is None:
        balance = models.HrLeaveBalance(
            company_id=company_id,
            employee_id=emp.id,
            leave_type_id=leave_type.id,
            year=year,
            entitled_days=leave_type.days_per_year,
            carried_days=Decimal("0"),
            used_days=Decimal("0"),
        )
        db.add(balance)
        db.flush()
    return balance


def _attendance_metrics_for(db: Session, company_id: int, employee_id: int, status_value: str, check_in: Optional[str], check_out: Optional[str]) -> tuple[int, int]:
    assignment = (
        db.query(models.HrShiftAssignment)
        .filter(models.HrShiftAssignment.company_id == company_id, models.HrShiftAssignment.employee_id == employee_id)
        .one_or_none()
    )
    shift = assignment.shift if assignment else None
    return _compute_attendance_metrics(shift, status_value, check_in, check_out)


def _check_leave_overlap(
    db: Session,
    company_id: int,
    employee_id: int,
    from_date: date,
    to_date: date,
    exclude_request_id: Optional[int] = None,
) -> None:
    """يرفض التعارض مع أي طلب معلّق/معتمد لنفس الموظف يغطي أيًّا من الأيام نفسها."""
    q = db.query(models.HrLeaveRequest).filter(
        models.HrLeaveRequest.company_id == company_id,
        models.HrLeaveRequest.employee_id == employee_id,
        models.HrLeaveRequest.status.in_(("pending", "approved")),
        models.HrLeaveRequest.from_date <= to_date,
        models.HrLeaveRequest.to_date >= from_date,
    )
    if exclude_request_id:
        q = q.filter(models.HrLeaveRequest.id != exclude_request_id)
    if q.first():
        raise HTTPException(status.HTTP_409_CONFLICT, "تعارض مع طلب إجازة آخر لنفس الموظف في نفس الفترة")


def _decided_leave_request_out(row: models.HrLeaveRequest) -> schemas.HrLeaveRequestOut:
    return schemas.HrLeaveRequestOut.model_validate(row)


_PAYROLL_PAYABLE_CODE = "2140"  # رواتب مستحقة
_PAYROLL_ACCRUED_CODE = "2120"  # خصومات محتجزة تحت مصاريف مستحقة


def _month_bounds(year: int, month: int) -> tuple[date, date]:
    """أول وآخر يوم في الشهر الميلادي."""
    last = date(year + (month == 12), (month % 12) + 1, 1) - timedelta(days=1)
    return date(year, month, 1), last


def _employee_base_salary(emp: models.HrEmployee) -> Decimal:
    """الراتب الأساسي: راتب عقد نشط إن وُجد وإلا أساسي الموظف."""
    contract_salary = None
    for contract in getattr(emp, "contracts", []):
        if contract.status == "active":
            contract_salary = contract.basic_salary
            break
    return Decimal(contract_salary or emp.basic_salary or 0)


def _component_value(component: models.HrSalaryComponent, base_salary: Decimal) -> Decimal:
    """قيمة مكوّن شهري: مبلغ ثابت أو نسبة من الراتب الأساسي."""
    if component.amount_mode == "percent_of_base":
        return (base_salary * Decimal(component.percent_value or 0) / Decimal("100")).quantize(Decimal("0.01"))
    return Decimal(component.fixed_amount or 0).quantize(Decimal("0.01"))


def _overlap_days(a_from: date, a_to: date, b_from: date, b_to: date) -> int:
    """عدد الأيام المتقاطعة بين فترتين (شامل الطرفين)."""
    start = max(a_from, b_from)
    end = min(a_to, b_to)
    return max(0, (end - start).days + 1)


def _advance_installment_due(db: Session, adv: models.HrAdvance, year: int, month: int) -> Optional[Decimal]:
    """قسط السلفة المستحق لشهر المسير (None لخارجه) — لا يتجاوز المتبقي المخصوم فعلاً."""
    months_in = (year - adv.start_year) * 12 + month - adv.start_month + 1
    if months_in < 1 or months_in > adv.installments_count:
        return None
    consumed = (
        db.query(func.coalesce(func.sum(models.HrPayslipLine.amount), 0))
        .filter(models.HrPayslipLine.advance_id == adv.id)
        .scalar()
    )
    remaining = Decimal(adv.amount) - Decimal(consumed)
    if remaining <= 0:
        return None
    installment = (Decimal(adv.amount) / adv.installments_count).quantize(Decimal("0.01"))
    return min(installment, remaining).quantize(Decimal("0.01"))


def _generate_payslip(
    db: Session,
    company_id: int,
    run: models.HrPayrollRun,
    emp: models.HrEmployee,
    m_from: date,
    m_to: date,
    unpaid_type_ids: set[int],
) -> models.HrPayslip:
    """يبني قسيمة راتب موظف: الأساسي + الربح − الخصوم − غياب/إجازة غير مدفوعة."""
    base_salary = _employee_base_salary(emp)
    absent_days = (
        db.query(models.HrAttendance)
        .filter(
            models.HrAttendance.company_id == company_id,
            models.HrAttendance.employee_id == emp.id,
            models.HrAttendance.status == "absent",
            models.HrAttendance.work_date >= m_from,
            models.HrAttendance.work_date <= m_to,
        )
        .count()
    )
    days_in_month = (m_to - m_from).days + 1
    daily_rate = (base_salary / days_in_month).quantize(Decimal("0.01"))

    # أيام الإجازات غير المدفوعة المعتمدة المتقاطعة مع الشهر
    unpaid_leave_days = Decimal("0")
    if unpaid_type_ids:
        unpaid_reqs = (
            db.query(models.HrLeaveRequest)
            .filter(
                models.HrLeaveRequest.company_id == company_id,
                models.HrLeaveRequest.employee_id == emp.id,
                models.HrLeaveRequest.status == "approved",
                models.HrLeaveRequest.leave_type_id.in_(unpaid_type_ids),
                models.HrLeaveRequest.from_date <= m_to,
                models.HrLeaveRequest.to_date >= m_from,
            )
            .all()
        )
        for req in unpaid_reqs:
            unpaid_leave_days += Decimal(_overlap_days(req.from_date, req.to_date, m_from, m_to))

    absence_deduction = (daily_rate * Decimal(absent_days + unpaid_leave_days)).quantize(Decimal("0.01"))

    slip = models.HrPayslip(
        company_id=company_id,
        run_id=run.id,
        employee_id=emp.id,
        base_salary=base_salary,
        absent_days=absent_days,
        unpaid_leave_days=unpaid_leave_days,
        absence_deduction=absence_deduction,
        total_earnings=Decimal("0"),
        total_deductions=Decimal("0"),
        net_pay=Decimal("0"),
    )
    db.add(slip)
    db.flush()

    # السطور المجمدة: الأساسي + المكونات + خصم الغياب
    earnings = Decimal("0")
    db.add(models.HrPayslipLine(
        company_id=company_id, payslip_id=slip.id, category="earning",
        name="الراتب الأساسي", amount=base_salary,
    ))
    components = (
        db.query(models.HrSalaryComponent)
        .filter(
            models.HrSalaryComponent.company_id == company_id,
            models.HrSalaryComponent.employee_id == emp.id,
            models.HrSalaryComponent.is_active.is_(True),
        )
        .order_by(models.HrSalaryComponent.category, models.HrSalaryComponent.id)
        .all()
    )
    for comp in components:
        value = _component_value(comp, base_salary)
        if value == 0:
            continue
        line_cat = "earning" if comp.category == "earning" else "deduction"
        db.add(models.HrPayslipLine(
            company_id=company_id, payslip_id=slip.id, category=line_cat,
            name=comp.name, amount=value,
        ))
        if line_cat == "earning":
            earnings += value
        else:
            slip.total_deductions = Decimal(slip.total_deductions) + value

    # أقساط السلف المستحقة لشهر هذا المسير (لا تتجاوز المتبقي من كل سلفة)
    advances = (
        db.query(models.HrAdvance)
        .filter(
            models.HrAdvance.company_id == company_id,
            models.HrAdvance.employee_id == emp.id,
            models.HrAdvance.status == "active",
        )
        .order_by(models.HrAdvance.id)
        .all()
    )
    for adv in advances:
        due = _advance_installment_due(db, adv, run.year, run.month)
        if due is None:
            continue
        db.add(models.HrPayslipLine(
            company_id=company_id, payslip_id=slip.id, category="deduction",
            name=f"قسط سلفة {adv.advance_code}", amount=due, advance_id=adv.id,
            notes=f"{adv.amount} على {adv.installments_count} قسطاً",
        ))
        slip.total_deductions = Decimal(slip.total_deductions) + due

    # ساعات العمل الإضافي المعتمدة خلال فترة هذا المسير
    overtime_records = (
        db.query(models.HrAttendance)
        .filter(
            models.HrAttendance.company_id == company_id,
            models.HrAttendance.employee_id == emp.id,
            models.HrAttendance.work_date >= m_from,
            models.HrAttendance.work_date <= m_to,
            models.HrAttendance.overtime_minutes > 0,
            models.HrAttendance.overtime_approved.is_(True),
        )
        .all()
    )
    if overtime_records:
        # حساب أجر الساعة القياسي: الراتب الأساسي / (أيام الشهر × 8 ساعات)
        hourly_rate = (daily_rate / Decimal("8")).quantize(Decimal("0.01"))
        total_ot_pay = Decimal("0")
        total_ot_mins = 0
        multipliers = {
            "day": Decimal("1.35"),      # إضافي نهاري (ساعة + 35%)
            "night": Decimal("1.70"),    # إضافي ليلي (ساعة + 70%)
            "holiday": Decimal("2.00"),  # إضافي عطلات ومناسبات (مثلي الأجر)
        }
        for rec in overtime_records:
            ot_mins = rec.overtime_minutes or 0
            total_ot_mins += ot_mins
            ot_hours = Decimal(str(ot_mins)) / Decimal("60")
            mult = multipliers.get(rec.overtime_type or "day", Decimal("1.35"))
            total_ot_pay += (ot_hours * hourly_rate * mult)

        total_ot_pay = total_ot_pay.quantize(Decimal("0.01"))
        if total_ot_pay > 0:
            ot_hours_display = round(total_ot_mins / 60, 1)
            db.add(models.HrPayslipLine(
                company_id=company_id, payslip_id=slip.id, category="earning",
                name=f"ساعات عمل إضافية ({ot_hours_display} س)", amount=total_ot_pay,
            ))
            earnings += total_ot_pay

    deductions = Decimal(slip.total_deductions)
    if absence_deduction > 0:
        db.add(models.HrPayslipLine(
            company_id=company_id, payslip_id=slip.id, category="absence",
            name=f"خصم غياب ({absent_days} يوم) / إجازة غير مدفوعة ({unpaid_leave_days} يوم)",
            amount=absence_deduction,
        ))
        deductions += absence_deduction
    slip.total_earnings = earnings
    slip.total_deductions = deductions
    slip.net_pay = (Decimal(base_salary) + earnings - deductions).quantize(Decimal("0.01"))
    # الجلسات بـ autoflush=False (اختبارات/توليد) — الالتزام هنا يضمن أن حساب
    # إجماليات المسير لاحقاً بلغة SQL يرَا القيم النهائية.
    db.flush()
    return slip


def _recompute_run_totals(db: Session, run: models.HrPayrollRun) -> None:
    rows = (
        db.query(
            func.count(models.HrPayslip.id),
            func.coalesce(func.sum(models.HrPayslip.base_salary) + func.sum(models.HrPayslip.total_earnings), 0),
            func.coalesce(func.sum(models.HrPayslip.total_deductions), 0),
            func.coalesce(func.sum(models.HrPayslip.net_pay), 0),
        )
        .filter(models.HrPayslip.run_id == run.id)
        .one()
    )
    run.employees_count = rows[0]
    run.total_gross = Decimal(rows[1]).quantize(Decimal("0.01"))
    run.total_deductions = Decimal(rows[2]).quantize(Decimal("0.01"))
    run.total_net = Decimal(rows[3]).quantize(Decimal("0.01"))


def _regenerate_run(db: Session, company_id: int, run: models.HrPayrollRun) -> None:
    """تفريغ وإعادة توليد بايسليبات المسير (مسودّة فقط) ببيانات الحضور/الإجازات الحالية."""
    db.query(models.HrPayslipLine).filter(
        models.HrPayslipLine.payslip_id.in_(db.query(models.HrPayslip.id).filter(models.HrPayslip.run_id == run.id))
    ).delete(synchronize_session=False)
    db.query(models.HrPayslip).filter(models.HrPayslip.run_id == run.id).delete(synchronize_session=False)
    db.flush()

    m_from, m_to = _month_bounds(run.year, run.month)
    unpaid_ids = {
        lt.id for lt in db.query(models.HrLeaveType)
        .filter(models.HrLeaveType.company_id == company_id, models.HrLeaveType.is_paid.is_(False))
        .all()
    }
    employees = (
        db.query(models.HrEmployee)
        .filter(models.HrEmployee.company_id == company_id, models.HrEmployee.is_active.is_(True))
        .order_by(models.HrEmployee.id)
        .all()
    )
    for emp in employees:
        if _employee_base_salary(emp) <= 0:
            continue  # موظف بلا راتب معروف: لا قسيمة
        _generate_payslip(db, company_id, run, emp, m_from, m_to, unpaid_ids)
    _recompute_run_totals(db, run)


_EOSB_FIRST5_DAYS_PER_YEAR = 21  # 21 يوم راتب لكل سنة من أول 5 سنوات
_EOSB_AFTER5_DAYS_PER_YEAR = 30  # 30 يوم لكل سنة بعد الخامسة


def _eosb_days_and_service(hire_date: date, term_date: date) -> tuple[int, Decimal, Decimal]:
    """(أيام الخدمة، سنوات الخدمة، أيام EOSB): 21 يوم/سنة لأول 5 سنوات ثم 30، تناسب جزئي بالأيام/365.25."""
    if term_date < hire_date:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "تاريخ الإنهاء قبل تاريخ التعيين")
    service_days = (term_date - hire_date).days + 1
    years = Decimal(service_days) / Decimal("365.25")
    first = min(years, Decimal("5"))
    after = max(Decimal("0"), years - Decimal("5"))
    eosb_days = (first * _EOSB_FIRST5_DAYS_PER_YEAR + after * _EOSB_AFTER5_DAYS_PER_YEAR).quantize(Decimal("0.1"))
    return service_days, years.quantize(Decimal("0.01")), eosb_days


def _correction_or_404(db: Session, correction_id: int) -> models.HrAttendanceCorrection:
    row = (
        db.query(models.HrAttendanceCorrection)
        .filter(models.HrAttendanceCorrection.company_id == db.info["company_id"], models.HrAttendanceCorrection.id == correction_id)
        .one_or_none()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "طلب التصحيح غير موجود")
    return row


_STAGE_ORDER = ["applied", "screening", "interview", "offer"]


def _posting_or_404(db: Session, posting_id: int) -> models.HrJobPosting:
    row = (
        db.query(models.HrJobPosting)
        .filter(models.HrJobPosting.company_id == db.info["company_id"], models.HrJobPosting.id == posting_id)
        .one_or_none()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "إعلان التوظيف غير موجود")
    return row


def _applicant_or_404(db: Session, applicant_id: int) -> models.HrJobApplicant:
    row = (
        db.query(models.HrJobApplicant)
        .filter(models.HrJobApplicant.company_id == db.info["company_id"], models.HrJobApplicant.id == applicant_id)
        .one_or_none()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "المتقدم غير موجود")
    return row
