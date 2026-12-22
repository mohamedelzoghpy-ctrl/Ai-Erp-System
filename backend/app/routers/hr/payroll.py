"""HR — الرواتب: المكونات + المسيرات + الصرف النقدي + السلف + النماذج الحكومية + التسويات + WPS
(مقسّم من hr.py الأحادي — تدقيق 2026-11-18)."""

from datetime import date
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from ... import models, schemas
from ...audit import audit
from ...database import get_db
from ...deps import get_current_user, require_manager, require_permission_or_role, user_role
from ...pagination import paginate
from ...permissions import apply_field_masks
from .common import (
    _PAYROLL_ACCRUED_CODE,
    _PAYROLL_PAYABLE_CODE,
    _employee_base_salary,
    _employee_or_404,
    _eosb_days_and_service,
    _regenerate_run,
)

router = APIRouter(prefix="/hr", tags=["hr"])


# ------------------------------------------------------------------ salary components

@router.get("/salary-components", response_model=List[schemas.HrSalaryComponentOut])
def list_salary_components(
    employee_id: Optional[int] = None,
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    q = db.query(models.HrSalaryComponent).filter(models.HrSalaryComponent.company_id == db.info["company_id"])
    if employee_id:
        q = q.filter(models.HrSalaryComponent.employee_id == employee_id)
    return q.order_by(models.HrSalaryComponent.employee_id, models.HrSalaryComponent.category, models.HrSalaryComponent.id).all()


@router.post("/salary-components", response_model=schemas.HrSalaryComponentOut, status_code=status.HTTP_201_CREATED)
def create_salary_component(payload: schemas.HrSalaryComponentCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    company_id = db.info["company_id"]
    emp = _employee_or_404(db, payload.employee_id)
    name = payload.name.strip()
    if db.query(models.HrSalaryComponent).filter(
        models.HrSalaryComponent.company_id == company_id,
        models.HrSalaryComponent.employee_id == emp.id,
        models.HrSalaryComponent.name == name,
    ).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "اسم المكوّن مستخدم بالفعل لهذا الموظف")
    if payload.amount_mode == "fixed" and payload.fixed_amount is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "المكوّن الثابت يتطلب قيمة المبلغ")
    if payload.amount_mode == "percent_of_base" and payload.percent_value is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "مكوّن النسبة يتطلب قيمة النسبة المئوية")
    row = models.HrSalaryComponent(
        company_id=company_id,
        employee_id=emp.id,
        category=payload.category,
        name=name,
        amount_mode=payload.amount_mode,
        fixed_amount=payload.fixed_amount,
        percent_value=payload.percent_value,
        is_active=payload.is_active,
        notes=payload.notes,
        created_by=user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    audit(db, user, "create", "hr_salary_component", row, f"{emp.code} · {row.name} · {row.category}")
    return row


@router.patch("/salary-components/bulk", response_model=schemas.HrSalaryComponentBulkOut)
def bulk_update_salary_components(payload: schemas.HrSalaryComponentBulkIn, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    """تحديث جماعي لبند راتب باسم محدد على كل الموظفين — لتعديل نسب التأمينات/الضريبة بعد البذر من مكان واحد."""
    company_id = db.info["company_id"]
    base = db.query(models.HrSalaryComponent).filter(
        models.HrSalaryComponent.company_id == company_id,
        models.HrSalaryComponent.name == payload.name.strip(),
        models.HrSalaryComponent.category == payload.category,
    )
    count = base.count()
    updates: dict = {}
    if payload.percent_value is not None:
        updates["percent_value"] = payload.percent_value
    if payload.is_active is not None:
        updates["is_active"] = payload.is_active
    if updates and count:
        base.update(updates, synchronize_session=False)
    audit(db, user, "update", "hr_salary_component_bulk", None, f"تحديث جماعي «{payload.name}»: {count} بند · {updates}")
    db.commit()
    return schemas.HrSalaryComponentBulkOut(updated_count=int(count if updates else 0))


@router.patch("/salary-components/{component_id}", response_model=schemas.HrSalaryComponentOut)
def update_salary_component(component_id: int, payload: schemas.HrSalaryComponentUpdate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = db.query(models.HrSalaryComponent).filter(models.HrSalaryComponent.company_id == db.info["company_id"], models.HrSalaryComponent.id == component_id).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "المكوّن غير موجود")
    data = payload.model_dump(exclude_unset=True)
    if data.get("amount_mode") == "fixed" and data.get("fixed_amount") is None and row.fixed_amount is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "المكوّن الثابت يتطلب قيمة المبلغ")
    if data.get("amount_mode") == "percent_of_base" and data.get("percent_value") is None and row.percent_value is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "مكوّن النسبة يتطلب قيمة النسبة")
    for field, value in data.items():
        setattr(row, field, value)
    audit(db, user, "update", "hr_salary_component", row, row.name)
    db.commit()
    db.refresh(row)
    return row


@router.delete("/salary-components/{component_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_salary_component(component_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    row = db.query(models.HrSalaryComponent).filter(models.HrSalaryComponent.company_id == db.info["company_id"], models.HrSalaryComponent.id == component_id).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "المكوّن غير موجود")
    audit(db, user, "delete", "hr_salary_component", row.id, f"{row.name}")  # type: ignore[union-attr]
    db.delete(row)
    db.commit()


# ------------------------------------------------------------------ payroll runs

@router.get("/payroll-runs", response_model=List[schemas.HrPayrollRunOut])
def list_payroll_runs(
    response: Response,
    run_status: Optional[str] = None,
    year: Optional[int] = None,
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    q = db.query(models.HrPayrollRun).filter(models.HrPayrollRun.company_id == db.info["company_id"])
    if run_status:
        q = q.filter(models.HrPayrollRun.status == run_status)
    if year:
        q = q.filter(models.HrPayrollRun.year == year)
    rows = paginate(q, response, skip, limit, models.HrPayrollRun.year.desc(), models.HrPayrollRun.month.desc(), models.HrPayrollRun.id.desc())
    _attach_paid_payment(db, db.info["company_id"], rows)
    return rows


@router.post("/payroll-runs", response_model=schemas.HrPayrollRunOut, status_code=status.HTTP_201_CREATED)
def create_payroll_run(payload: schemas.HrPayrollRunCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    """إنشاء مسير شهري مسودّة وتوليد القسائم تلقائياً (الشهر مرفوق إن وُجد)."""
    company_id = db.info["company_id"]
    if db.query(models.HrPayrollRun).filter(
        models.HrPayrollRun.company_id == company_id, models.HrPayrollRun.year == payload.year, models.HrPayrollRun.month == payload.month
    ).first():
        raise HTTPException(status.HTTP_409_CONFLICT, f"يوجد مسير للشهر {payload.year}-{int(payload.month):02d} بالفعل")
    run = models.HrPayrollRun(
        company_id=company_id,
        year=payload.year,
        month=payload.month,
        note=payload.note,
        created_by=user.id,
    )
    db.add(run)
    db.flush()
    _regenerate_run(db, company_id, run)
    audit(db, user, "create", "hr_payroll_run", run, f"مسير {run.period_label} · {run.employees_count} موظف · صافي {run.total_net}")
    db.commit()
    db.refresh(run)
    return run


@router.post("/payroll-runs/{run_id}/recalculate", response_model=schemas.HrPayrollRunOut)
def recalculate_payroll_run(run_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    """إعادة توليد القسائم من الحضور/الإجازات/المكوّنات الحالية (مسودّة فقط)."""
    run = db.query(models.HrPayrollRun).filter(models.HrPayrollRun.company_id == db.info["company_id"], models.HrPayrollRun.id == run_id).one_or_none()
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "المسير غير موجود")
    if run.status != "draft":  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_409_CONFLICT, "المسير مُرحَّل — لا يمكن إعادة حسابه")
    _regenerate_run(db, db.info["company_id"], run)
    audit(db, user, "update", "hr_payroll_run", run, f"إعادة حساب {run.period_label} · صافي {run.total_net}")  # type: ignore[union-attr]
    db.commit()
    db.refresh(run)
    return run


@router.post("/payroll-runs/{run_id}/post", response_model=schemas.HrPayrollRunOut)
def post_payroll_run(run_id: int, payload: schemas.HrPayrollRunPost, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    """ترحيل المسير: يقفل القسائم وينشئ قيداً متوازناً في دفتر الأستاذ.

    مدين مصروف الرواتب (5210) بمجموع المستحق، دائن رواتب مستحقة (2140) بالصافي،
    ودائن مصاريف مستحقة (2120) بقيمة الخصومات المحتجزة غير الغياب.
    """
    company_id = db.info["company_id"]
    run = db.query(models.HrPayrollRun).filter(models.HrPayrollRun.company_id == company_id, models.HrPayrollRun.id == run_id).one_or_none()
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "المسير غير موجود")
    if run.status != "draft":  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_409_CONFLICT, "المسير مُرحَّل بالفعل")
    if run.total_net == 0 and run.total_gross == 0:  # type: ignore[operator]
        raise HTTPException(422, "المسير فارغ (لا موظف براتب) — لا يُرحَّل")

    from ...accounting import AccountingEngine, seed_default_coa
    seed_default_coa(db, company_id)

    expense = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "5210").first()
    payable = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == _PAYROLL_PAYABLE_CODE).first()
    if not expense or not payable:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "حسابات الرواتب (5210/2140) غير موجودة — هيّئ شجرة الحسابات أولًا")
    total_gross = Decimal(run.total_gross)  # type: ignore[arg-type]
    total_net = Decimal(run.total_net)  # type: ignore[arg-type]
    # خصم الغياب يخفّض المصروف نفسه (لا يستحق لأي جهة)؛ أما الخصومات
    # المحتجزة من الموظف فتبعد مستحقة لطرفها (تأمينات/تأمين…) في 2120.
    absence_total = Decimal(
        db.query(func.coalesce(func.sum(models.HrPayslip.absence_deduction), 0)).filter(models.HrPayslip.run_id == run.id).scalar()
    ).quantize(Decimal("0.01"))
    withheld = (Decimal(run.total_deductions) - absence_total).quantize(Decimal("0.01"))  # type: ignore[arg-type]
    expense_amount = (total_gross - absence_total).quantize(Decimal("0.01"))
    items: List[dict] = []
    if expense_amount > 0:
        items.append({"account_id": expense.id, "debit": expense_amount, "credit": Decimal("0"), "notes": f"مسير {run.period_label}"})
    if total_net > 0:
        items.append({"account_id": payable.id, "debit": Decimal("0"), "credit": total_net, "notes": "رواتب مستحقة"})
    if withheld > 0:
        accrued = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == _PAYROLL_ACCRUED_CODE).first()
        if not accrued:
            db.rollback()
            raise HTTPException(status.HTTP_409_CONFLICT, "حساب الخصومات المحتجزة (2120) غير موجود — هيّئ شجرة الحسابات أولًا")
        items.append({"account_id": accrued.id, "debit": Decimal("0"), "credit": withheld, "notes": "خصومات محتجزة"})
    entry = AccountingEngine.create_entry(
        db=db, company_id=company_id, user_id=user.id,
        description=f"مسير رواتب {run.period_label}",
        items=items,
        reference=f"HR-PAY-{run.id}",
    )
    db.flush()
    run.status = "posted"  # type: ignore[assignment]
    run.journal_entry_id = entry.id  # type: ignore
    run.posted_by = user.id
    if payload.note and not run.note:  # type: ignore[union-attr]
        run.note = payload.note  # type: ignore[assignment]
    audit(db, user, "post", "hr_payroll_run", run, f"ترحيل {run.period_label} · صافي {total_net} · قيد #{entry.id}")  # type: ignore[union-attr]
    db.commit()
    db.refresh(run)
    return run


def _attach_paid_payment(db: Session, company_id: int, runs) -> None:
    """حالة صرف المسير مشتقة من وجود سند غير ملغي بمرجع HRPAY-{run_id} — بلا حالة مخزنة تتزامن.

    إلغاء السند من شاشة الدفعات يجعل المسير قابلاً للصرف مجددًا تلقائيًا."""
    ids = [int(r.id) for r in runs]
    if not ids:
        return
    refs = [f"HRPAY-{rid}" for rid in ids]
    rows = db.query(models.Payment).filter(
        models.Payment.company_id == company_id,
        models.Payment.status == "posted",
        models.Payment.kind == "payment",  # سند صرف فقط — مرجع مكتوب يدويًا في سند قبض لا يعدّ المسير مصروفًا
        models.Payment.reference.in_(refs),
    ).all()
    by_run = {int(p.reference.removeprefix("HRPAY-")): p.id for p in rows if p.reference}
    for r in runs:
        r.paid_payment_id = by_run.get(int(r.id))  # attribute عابر للسيريليزيشن


@router.post("/payroll-runs/{run_id}/pay", response_model=schemas.HrPayrollRunOut)
def pay_payroll_run(run_id: int, payload: schemas.HrPayrollRunPay, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    """صرف مسير مُرحَّل نقديًا (تدقيق 2026-11-18 — كانت الرواتب استحقاقًا بلا صرف نقدي).

    سند دفع بلا طرف: مدين رواتب مستحقة (2140) / دائن خزينة-بنك، ويُحدَّث رصيد الخزينة.
    القيد بمرجع PAY-{payment_id} فـ void_payment يعكسه تلقائيًا عند إلغاء السند."""
    from datetime import date as _date
    from decimal import Decimal as _Decimal
    from ...accounting import local_today

    company_id = db.info["company_id"]
    run = db.query(models.HrPayrollRun).filter(models.HrPayrollRun.company_id == company_id, models.HrPayrollRun.id == run_id).with_for_update().one_or_none()
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "المسير غير موجود")
    if run.status != "posted":  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_409_CONFLICT, "المسير غير مُرحَّل — الصرف بعد الترحيل فقط")
    total_net = _Decimal(str(run.total_net))  # type: ignore[arg-type]
    if total_net <= 0:
        raise HTTPException(422, "المسير بلا صافي صرف")
    if payload.safe_id is None and payload.bank_id is None:
        raise HTTPException(422, "اختر خزينة أو بنك للصرف")
    existing = db.query(models.Payment).filter(
        models.Payment.company_id == company_id,
        models.Payment.status == "posted",
        models.Payment.kind == "payment",  # سند صرف فقط — يطابق اشتقاق الحالة في _attach_paid_payment
        models.Payment.reference == f"HRPAY-{run.id}",
    ).first()
    if existing is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"المسير مصروف بسند #{existing.id} — ألغِ السند أولًا لإعادة الصرف")
    paid_on = payload.paid_on or local_today()  # توقيت التشغيل المحلي — نفس مرجع بقية نقاط الترحيل
    if paid_on > _date.today():
        raise HTTPException(422, "paid_on cannot be in the future")

    from ...accounting import AccountingEngine, link_bank_coa, link_safe_coa, seed_default_coa
    seed_default_coa(db, company_id)
    cash_acc_id = None
    if payload.safe_id is not None:
        safe = db.get(models.Safe, payload.safe_id)
        if safe is None or safe.company_id != company_id or not safe.is_active:
            raise HTTPException(422, "الخزينة غير صالحة")
        link_safe_coa(db, safe, company_id)
        cash_acc_id = safe.chart_account_id
    else:
        bank = db.get(models.Bank, payload.bank_id)
        if bank is None or bank.company_id != company_id or not bank.is_active:
            raise HTTPException(422, "البنك غير صالح")
        link_bank_coa(db, bank, company_id)
        cash_acc_id = bank.chart_account_id
    payable = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == _PAYROLL_PAYABLE_CODE).first()
    if not payable or not cash_acc_id:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "حسابات الصرف (2140/الخزينة) غير جاهزة — هيّئ شجرة الحسابات واربط الخزينة/البنك بها")

    p = models.Payment(
        kind="payment",  # type: ignore
        safe_id=payload.safe_id,  # type: ignore
        bank_id=payload.bank_id,  # type: ignore
        amount=total_net,  # type: ignore
        method=("cash" if payload.safe_id is not None else "bank"),  # type: ignore
        reference=f"HRPAY-{run.id}",  # type: ignore
        notes=payload.note or f"صرف مسير رواتب {run.period_label}",  # type: ignore
        paid_on=paid_on,  # type: ignore
        created_by=user.id,  # type: ignore
    )
    db.add(p)
    db.flush()
    AccountingEngine.create_entry(
        db=db, company_id=company_id, user_id=user.id,
        description=f"Payment {p.id}: صرف مسير رواتب {run.period_label}",
        items=[
            {"account_id": payable.id, "debit": total_net, "credit": _Decimal("0"), "notes": f"مسير {run.period_label}"},
            {"account_id": cash_acc_id, "debit": _Decimal("0"), "credit": total_net, "notes": "صرف نقدي"},
        ],
        reference=f"PAY-{p.id}",
        date=paid_on,
    )
    # رصيد الخزينة/البنك — نفس دلالة create_payment (الصرف ينقص الرصيد)
    if payload.safe_id is not None:
        safe = db.get(models.Safe, payload.safe_id)
        if safe is not None:
            safe.balance = (safe.balance or 0) - total_net
    else:
        bank = db.get(models.Bank, payload.bank_id)
        if bank is not None:
            bank.balance = (bank.balance or 0) - total_net
    audit(db, user, "pay", "hr_payroll_run", run, f"صرف {run.period_label} بسند #{p.id} · صافي {total_net}")  # type: ignore[union-attr]
    db.commit()
    db.refresh(run)
    run.paid_payment_id = p.id
    return run


@router.delete("/payroll-runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_payroll_run(run_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    """حذف مسير مسودّة فقط؛ المُرحّل يتطلب أثراً محاسـبياً ولا يُحذف."""
    run = db.query(models.HrPayrollRun).filter(models.HrPayrollRun.company_id == db.info["company_id"], models.HrPayrollRun.id == run_id).one_or_none()
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "المسير غير موجود")
    if run.status != "draft":  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_409_CONFLICT, "المسير مُرحَّل — مرتبط بقيد محاسبي ولا يُحذف")
    audit(db, user, "delete", "hr_payroll_run", run.id, f"مسير {run.period_label}")  # type: ignore[union-attr]
    db.delete(run)
    db.commit()


@router.get("/employees/{employee_id}/ledger", response_model=schemas.HrEmployeeLedgerOut)
def get_employee_ledger(
    employee_id: int,
    db: Session = Depends(get_db),
    _: models.User = Depends(require_permission_or_role("hr.payslip.view", "admin", "manager")),
):
    """كشف حساب موظف مجمّع: الرواتب المسجلة، السلف، والمستحقات المتبقية."""
    company_id = db.info["company_id"]
    emp = db.query(models.HrEmployee).filter(models.HrEmployee.company_id == company_id, models.HrEmployee.id == employee_id).one_or_none()
    if emp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الموظف غير موجود")

    # الرواتب المستحقة (المُرحّلة)
    payslips = db.query(models.HrPayslip, models.HrPayrollRun).join(
        models.HrPayrollRun, models.HrPayslip.run_id == models.HrPayrollRun.id
    ).filter(
        models.HrPayslip.employee_id == employee_id,
        models.HrPayrollRun.company_id == company_id,
        models.HrPayrollRun.status == "posted",
    ).order_by(models.HrPayrollRun.year, models.HrPayrollRun.month).all()
    _attach_paid_payment(db, company_id, [run for _, run in payslips])
    total_earned = sum((s.net_pay for s, _ in payslips), Decimal("0"))
    unpaid = sum((s.net_pay for s, run in payslips if not run.paid_payment_id), Decimal("0"))
    total_advances = Decimal("0")
    for adv in db.query(models.HrAdvance).filter_by(
        company_id=company_id, employee_id=employee_id, status="active"
    ):
        consumed = db.query(func.sum(models.HrPayslipLine.amount)).join(
            models.HrPayslip, models.HrPayslip.id == models.HrPayslipLine.payslip_id
        ).join(models.HrPayrollRun, models.HrPayrollRun.id == models.HrPayslip.run_id).filter(
            models.HrPayslipLine.advance_id == adv.id,
            models.HrPayrollRun.company_id == company_id,
            models.HrPayrollRun.status == "posted",
        ).scalar() or Decimal("0")
        total_advances += max(Decimal("0"), Decimal(adv.amount) - consumed)

    return {
        "employee_id": emp.id,
        "employee_name": emp.full_name,
        "total_earned": float(total_earned),
        "total_advances_pending": float(total_advances),
        "balance": float(unpaid - total_advances),
        "payslips": [{"period": run.period_label, "net": float(p.net_pay), "paid": bool(run.paid_payment_id)} for p, run in payslips]
    }



@router.get("/payroll-runs/{run_id}/payslips", response_model=List[schemas.HrPayslipOut])
def list_run_payslips(
    run_id: int,
    db: Session = Depends(get_db),
    _: models.User = Depends(require_permission_or_role("hr.payslip.view", "admin", "manager")),
):
    run = db.query(models.HrPayrollRun).filter(models.HrPayrollRun.company_id == db.info["company_id"], models.HrPayrollRun.id == run_id).one_or_none()
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "المسير غير موجود")
    slips = (
        db.query(models.HrPayslip)
        .filter(models.HrPayslip.run_id == run_id)
        .order_by(models.HrPayslip.employee_id)
        .all()
    )
    result = []
    for slip in slips:
        out = schemas.HrPayslipOut.model_validate(slip)
        apply_field_masks("HrPayslip", out)
        result.append(out)
    return result


@router.get("/payslips/{payslip_id}", response_model=List[schemas.HrPayslipLineOut])
def list_payslip_lines(
    payslip_id: int,
    db: Session = Depends(get_db),
    _: models.User = Depends(require_permission_or_role("hr.payslip.view", "admin", "manager")),
):
    slip = (
        db.query(models.HrPayslip)
        .filter(models.HrPayslip.company_id == db.info["company_id"], models.HrPayslip.id == payslip_id)
        .one_or_none()
    )
    if slip is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "القسيمة غير موجودة")
    return (
        db.query(models.HrPayslipLine)
        .filter(models.HrPayslipLine.payslip_id == payslip_id)
        .order_by(models.HrPayslipLine.id)
        .all()
    )


# ------------------------------------------------------------------ السلف والتهيئة وحدود الموافقة (S4)

@router.get("/advances", response_model=List[schemas.HrAdvanceOut])
def list_advances(
    employee_id: Optional[int] = None,
    advance_status: Optional[str] = None,
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    q = db.query(models.HrAdvance).filter(models.HrAdvance.company_id == db.info["company_id"])
    if employee_id:
        q = q.filter(models.HrAdvance.employee_id == employee_id)
    if advance_status:
        q = q.filter(models.HrAdvance.status == advance_status)
    return q.order_by(models.HrAdvance.id.desc()).all()


@router.post("/payroll/seed-eg-components", response_model=schemas.HrSeedEgComponentsOut)
def seed_eg_salary_components(payload: schemas.HrSeedEgComponentsIn, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    """تهيئة خصومات مصرية جاهزة (تأمينات 11% + ضريبة) لموظفين محددين — أو كل الموظفين النشطين.

    المكونات تُبنى لكل موظف إذا لم تكن لديه بالفعل (حسب الاسم). عدّل النسب لاحقًا من بنود الراتب.
    """
    company_id = db.info["company_id"]
    if payload.employee_ids:
        employees = (
            db.query(models.HrEmployee)
            .filter(models.HrEmployee.company_id == company_id, models.HrEmployee.id.in_(payload.employee_ids))
            .all()
        )
    else:
        employees = (
            db.query(models.HrEmployee)
            .filter(models.HrEmployee.company_id == company_id, models.HrEmployee.status == "active")
            .all()
        )
    defaults = [
        {"name": "التأمينات الاجتماعية (حصة الموظف)", "percent": 11.0, "notes": "حصة الموظف الافتراضية 11% من الراتب الأساسي — عدّلها وفق نصيبك المؤمن عليه"},
        {"name": "ضريبة الدخل المصري", "percent": 10.0, "notes": "نسبة مبدئية قابلة للتعديل — الشريحة الفعلية تختلف حسب صافي الدخل السنوي"},
    ]
    created_count = 0
    skipped_count = 0
    for emp in employees:
        for d in defaults:
            exists = db.query(models.HrSalaryComponent).filter(
                models.HrSalaryComponent.company_id == company_id,
                models.HrSalaryComponent.employee_id == emp.id,
                models.HrSalaryComponent.category == "deduction",
                models.HrSalaryComponent.name == d["name"],
            ).first()
            if exists is not None:
                skipped_count += 1
                continue
            db.add(models.HrSalaryComponent(
                company_id=company_id,  # type: ignore
                employee_id=emp.id,  # type: ignore
                category="deduction",  # type: ignore
                name=d["name"],  # type: ignore
                amount_mode="percent_of_base",  # type: ignore
                percent_value=d["percent"],  # type: ignore
                is_active=True,  # type: ignore
                notes=d["notes"],  # type: ignore
                created_by=user.id,
            ))
            created_count += 1
    audit(db, user, "create", "hr_salary_components", None, f"تهيئة خصومات مصرية: {created_count} أُنشئ · {skipped_count} موجود مسبقًا ({len(employees)} موظف)")
    db.commit()
    return schemas.HrSeedEgComponentsOut(created_count=created_count, skipped_count=skipped_count, employees=len(employees))


@router.get("/approval-limits", response_model=schemas.HrApprovalLimitPage)
def list_approval_limits(db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    """حدود الموافقة على السلف + قائمة المدراء لاختيار من يُضبط له حد."""
    company_id = db.info["company_id"]
    rows = (
        db.query(models.HrAdvanceApprovalLimit, models.User)
        .join(models.User, models.User.id == models.HrAdvanceApprovalLimit.user_id)
        .filter(models.HrAdvanceApprovalLimit.company_id == company_id)
        .order_by(models.User.username)
        .all()
    )
    managers = (
        db.query(models.User)
        .filter(models.User.is_active.is_(True), models.User.role.in_(["admin", "manager"]))
        .order_by(models.User.username)
        .all()
    )
    return schemas.HrApprovalLimitPage(
        limits=[schemas.HrApprovalLimitOut(user_id=u.id, username=u.username, max_amount=float(l.max_amount)) for l, u in rows],
        users=[schemas.HrApprovalLimitUserRow(id=u.id, username=u.username) for u in managers],
    )


@router.put("/approval-limits/{user_id}", response_model=schemas.HrApprovalLimitOut)
def set_approval_limit(user_id: int, payload: schemas.HrApprovalLimitIn, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """ضبط حد الموافقة على السلف لمستخدم — NULL = إلغاء الحد (غير محدود)."""
    company_id = db.info["company_id"]
    target = db.get(models.User, user_id)
    if target is None or not target.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "المستخدم غير موجود")
    if payload.max_amount is None:
        db.query(models.HrAdvanceApprovalLimit).filter(
            models.HrAdvanceApprovalLimit.company_id == company_id,
            models.HrAdvanceApprovalLimit.user_id == user_id,
        ).delete(synchronize_session=False)
        db.commit()
        return schemas.HrApprovalLimitOut(user_id=user_id, username=target.username, max_amount=0)
    limit = db.query(models.HrAdvanceApprovalLimit).filter(
        models.HrAdvanceApprovalLimit.company_id == company_id,
        models.HrAdvanceApprovalLimit.user_id == user_id,
    ).first()
    if limit is None:
        limit = models.HrAdvanceApprovalLimit(company_id=company_id, user_id=user_id, max_amount=payload.max_amount)  # type: ignore
        db.add(limit)
    else:
        limit.max_amount = payload.max_amount  # type: ignore
    audit(db, user, "update", "hr_approval_limit", user_id, f"حد سلف المستخدم {target.username}: {payload.max_amount}")
    db.commit()
    return schemas.HrApprovalLimitOut(user_id=user_id, username=target.username, max_amount=float(payload.max_amount))


@router.post("/attendance/import", response_model=schemas.HrAttendanceImportOut)
def import_attendance(payload: schemas.HrAttendanceImportIn, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """استيراد حضور من ملف جهاز البصمة (لصق CSV): كود الموظف، التاريخ، دخول، خروج.

    dry_run=True يفحص الصفوف فقط بلا كتابة — للمراجعة قبل التطبيق.
    التكرار داخل الطلب (نفس الموظف/اليوم مرتين) يُبلَّغ عنه ويُطبَّق أول سطر بدل
    الكتابة الصامتة فوقه. upsert لكل موظف/يوم — الموجود يُحدّث والمفقود يُنشأ.
    """
    company_id = db.info["company_id"]
    out = schemas.HrAttendanceImportOut(preview=payload.dry_run)
    seen_in_request: set = set()
    for idx, r in enumerate(payload.rows, start=1):
        try:
            emp = db.query(models.HrEmployee).filter(
                models.HrEmployee.company_id == company_id,
                models.HrEmployee.code == r.employee_code.strip(),
            ).first()
            if emp is None:
                raise ValueError(f"كود موظف غير معروف: {r.employee_code}")
            key = (r.employee_code.strip(), r.work_date)
            if key in seen_in_request:
                out.duplicates += 1
                raise ValueError(f"تكرار داخل الطلب: الموظف {r.employee_code} بتاريخ {r.work_date} ظهر في سطر سابق — يُطبَّق أول سطر فقط")
            seen_in_request.add(key)
            status_val = r.status or "present"
            existing = db.query(models.HrAttendance).filter(
                models.HrAttendance.company_id == company_id,
                models.HrAttendance.employee_id == emp.id,
                models.HrAttendance.work_date == r.work_date,
            ).first()
            if payload.dry_run:
                if existing is None:
                    out.created += 1
                else:
                    out.updated += 1
                continue  # فحص فقط — لا كتابة
            if existing is None:
                db.add(models.HrAttendance(
                    company_id=company_id,
                    employee_id=emp.id,
                    work_date=r.work_date,
                    status=status_val,
                    check_in=r.check_in,
                    check_out=r.check_out,
                    source="device",
                    created_by=user.id,
                ))
                out.created += 1
            else:
                existing.status = status_val
                if r.check_in is not None:
                    existing.check_in = r.check_in
                if r.check_out is not None:
                    existing.check_out = r.check_out
                existing.source = "device"
                out.updated += 1
        except Exception as exc:  # noqa: BLEINE001 — نجمع أخطاء الصفوف بدل إسقاط الدفعة كلها
            out.errors.append(f"سطر {idx}: {exc}")
    if payload.dry_run:
        return out  # فحص بلا كتابة ولا تدقيق
    audit(db, user, "create", "hr_attendance_import", None,
          f"استيراد حضور: {out.created} جديد · {out.updated} محدّث · {out.duplicates} مكرر · {len(out.errors)} خطأ")
    db.commit()
    return out


# ------------------------------------------------------------------ النماذج الحكومية

@router.get("/payroll-runs/{run_id}/form-6h.xlsx")
def download_form_6h(run_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    """نموذج 6ح — التأمينات الاجتماعية: أعمدة رسمية لكل مؤمن عليه من قسائم المسير."""
    from ...exports import XLSX_MIME, build_tables_xlsx

    company_id = db.info["company_id"]
    run = db.get(models.HrPayrollRun, run_id)
    if run is None or run.company_id != company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "المسير غير موجود")
    slips = (
        db.query(models.HrPayslip, models.HrEmployee)
        .join(models.HrEmployee, models.HrEmployee.id == models.HrPayslip.employee_id)
        .filter(models.HrPayslip.run_id == run_id)
        .order_by(models.HrEmployee.code)
        .all()
    )
    EMP_RATE, CO_RATE = 11.0, 18.75  # حصة الموظف / حصة الشركة من الأجر الخاضع
    rows = []
    total_emp = total_co = 0.0
    for slip, emp in slips:
        insurable = float(slip.base_salary or 0)
        emp_share = round(insurable * EMP_RATE / 100, 2)
        co_share = round(insurable * CO_RATE / 100, 2)
        total_emp += emp_share
        total_co += co_share
        rows.append([
            ("text", emp.code), ("text", emp.full_name), ("text", emp.national_id or ""),
            ("text", emp.insurance_number or ""), ("money", insurable),
            ("money", emp_share), ("money", co_share), ("money", round(emp_share + co_share, 2)),
        ])
    content = build_tables_xlsx(
        "نموذج 6ح — التأمينات الاجتماعية",
        f"مسير {run.year}-{int(run.month):02d} · حصة الموظف {EMP_RATE}% · حصة الشركة {CO_RATE}%",
        [("المؤمن عليهم", ["الكود", "الاسم", "الرقم القومي", "رقم التأمين", "الأجر الخاضع", "حصة الموظف", "حصة الشركة", "الإجمالي"], rows)],
    )
    return Response(content, media_type=XLSX_MIME, headers={"Content-Disposition": f"attachment; filename=form6h-{run.year}-{int(run.month):02d}.xlsx"})


@router.get("/payroll-runs/{run_id}/form-4.xlsx")
def download_form_4(run_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    """إقرار ضريبة كسب العمل: إجمالي المستحقات والخصومات والضريبة لكل موظف من قسائم المسير."""
    from ...exports import XLSX_MIME, build_tables_xlsx

    company_id = db.info["company_id"]
    run = db.get(models.HrPayrollRun, run_id)
    if run is None or run.company_id != company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "المسير غير موجود")
    slips = (
        db.query(models.HrPayslip, models.HrEmployee)
        .join(models.HrEmployee, models.HrEmployee.id == models.HrPayslip.employee_id)
        .filter(models.HrPayslip.run_id == run_id)
        .order_by(models.HrEmployee.code)
        .all()
    )
    slip_ids = [s.id for s, _e in slips]
    tax_by_slip: dict = {}
    if slip_ids:
        lines = db.query(models.HrPayslipLine).filter(models.HrPayslipLine.payslip_id.in_(slip_ids)).all()
        for line in lines:
            if line.category == "deduction" and "ضريبة" in (line.name or ""):
                tax_by_slip[line.payslip_id] = tax_by_slip.get(line.payslip_id, 0.0) + float(line.amount or 0)
    rows = []
    total_tax = 0.0
    for slip, emp in slips:
        tax = tax_by_slip.get(slip.id, 0.0)
        total_tax += tax
        rows.append([
            ("text", emp.code), ("text", emp.full_name), ("text", emp.national_id or ""),
            ("money", float(slip.base_salary or 0)), ("money", float(slip.total_earnings or 0)),
            ("money", float(slip.total_deductions or 0)), ("money", tax), ("money", float(slip.net_pay or 0)),
        ])
    content = build_tables_xlsx(
        "إقرار ضريبة كسب العمل (نموذج 4)",
        f"مسير {run.year}-{int(run.month):02d} · إجمالي الضريبة المقطوعة: {total_tax:.2f} ج.م",
        [("الموظفون", ["الكود", "الاسم", "الرقم القومي", "الأساسي", "إجمالي المستحقات", "إجمالي الخصومات", "الضريبة المقطوعة", "الصافي"], rows)],
    )
    return Response(content, media_type=XLSX_MIME, headers={"Content-Disposition": f"attachment; filename=form4-{run.year}-{int(run.month):02d}.xlsx"})


# ------------------------------------------------------------------ السلف (CRUD)

@router.post("/advances", response_model=schemas.HrAdvanceOut, status_code=status.HTTP_201_CREATED)
def create_advance(payload: schemas.HrAdvanceCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    company_id = db.info["company_id"]
    emp = _employee_or_404(db, payload.employee_id)
    # حد الموافقة على السلف: ما يتجاوز حد المُنشئ يُرفض (مدير المنصة ودور admin يتجاوزان)
    if not user.is_platform_admin and user_role(user) != "admin":
        limit = db.query(models.HrAdvanceApprovalLimit).filter(
            models.HrAdvanceApprovalLimit.company_id == company_id,
            models.HrAdvanceApprovalLimit.user_id == user.id,
        ).first()
        if limit is not None and Decimal(str(payload.amount)) > Decimal(str(limit.max_amount)):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"قيمة السلفة {payload.amount} تتجاوز حد الموافقة المسموح لك به ({limit.max_amount})",
            )
    row = models.HrAdvance(
        company_id=company_id,
        employee_id=emp.id,
        amount=payload.amount,
        installments_count=payload.installments_count,
        start_year=payload.start_year,
        start_month=payload.start_month,
        notes=payload.notes,
        created_by=user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    audit(db, user, "create", "hr_advance", row, f"{emp.code} · {row.amount} على {row.installments_count} قسطاً · من {row.start_year}-{int(row.start_month):02d}")
    return row


@router.patch("/advances/{advance_id}", response_model=schemas.HrAdvanceOut)
def update_advance(advance_id: int, payload: schemas.HrAdvanceUpdate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    """تغيير حالة السلفة فقط (تثبيت/إلغاء) — القيمة والأقساط مقفلَتان لحماية النفاذية المالية."""
    row = db.query(models.HrAdvance).filter(models.HrAdvance.company_id == db.info["company_id"], models.HrAdvance.id == advance_id).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "السلفة غير موجودة")
    data = payload.model_dump(exclude_unset=True)
    if "status" in data:
        row.status = data["status"]
    if data.get("notes") is not None:
        row.notes = data["notes"]
    audit(db, user, "update", "hr_advance", row, f"{row.advance_code} · الحالة: {row.status}")  # type: ignore[union-attr]
    db.commit()
    db.refresh(row)
    return row


@router.delete("/advances/{advance_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_advance(advance_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    """حذف سلفة لم تُخصم لها أقساط في أي مسير بعد."""
    row = db.query(models.HrAdvance).filter(models.HrAdvance.company_id == db.info["company_id"], models.HrAdvance.id == advance_id).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "السلفة غير موجودة")
    used = db.query(models.HrPayslipLine).filter(models.HrPayslipLine.advance_id == row.id).first()
    if used:
        raise HTTPException(status.HTTP_409_CONFLICT, "لا يمكن الحذف: قُسِّط منها في مسير — ألغِها مع منظومة القيود بدل الحذف")
    audit(db, user, "delete", "hr_advance", row.id, row.advance_code)  # type: ignore[union-attr]
    db.delete(row)
    db.commit()


# ------------------------------------------------------------------ التسويات النهائية + الأوفر تايم + WPS

@router.post("/employees/{employee_id}/settlement", response_model=schemas.HrSettlementOut, status_code=status.HTTP_201_CREATED)
def create_settlement(employee_id: int, payload: schemas.HrSettlementCreate, db: Session = Depends(get_db), user: models.User = Depends(require_manager)):
    """تسوية نهائية عند إنهاء الخدمة (سجل واحد لكل موظف): EOSB + إجازات غير مستخدمة − سلف متبقية."""
    company_id = db.info["company_id"]
    emp = db.get(models.HrEmployee, employee_id)
    if emp is None or emp.company_id != company_id:  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_404_NOT_FOUND, "الموظف غير موجود")
    if emp.status != "terminated" or not emp.terminated_at:  # type: ignore[operator]
        raise HTTPException(status.HTTP_409_CONFLICT, "التسوية النهائية تكون بعد إنهاء خدمة الموظف فقط")
    existing = db.query(models.HrSettlement).filter(models.HrSettlement.company_id == company_id, models.HrSettlement.employee_id == emp.id).one_or_none()  # type: ignore[arg-type]
    if existing:
        raise HTTPException(status.HTTP_409_CONFLICT, "توجد تسوية نهائية لهذا الموظف مسبقاً")

    base_salary = _employee_base_salary(emp)
    if base_salary <= 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "الموظف بلا راتب معروف — عنوان التسوية محتاج للأساس")
    service_days, service_years, eosb_days = _eosb_days_and_service(emp.hire_date, emp.terminated_at)  # type: ignore[arg-type]
    eosb_amount = (base_salary / Decimal("30") * eosb_days).quantize(Decimal("0.01"))

    # رصيد الإجازات المدفوعة غير المستخدمة (كل السنوات)
    unused_leave_days = Decimal("0")
    paid_balances = (
        db.query(models.HrLeaveBalance)
        .join(models.HrLeaveType, models.HrLeaveBalance.leave_type_id == models.HrLeaveType.id)
        .filter(
            models.HrLeaveBalance.company_id == company_id,
            models.HrLeaveBalance.employee_id == emp.id,
            models.HrLeaveType.is_paid.is_(True),
        )
        .all()
    )
    for b in paid_balances:
        unused_leave_days += b.remaining_days
    unused_leave_amount = (base_salary / Decimal("30") * unused_leave_days).quantize(Decimal("0.01"))

    # المتبقي من السلف النشطة
    advances_remaining = Decimal("0")
    for adv in (
        db.query(models.HrAdvance)
        .filter(models.HrAdvance.company_id == company_id, models.HrAdvance.employee_id == emp.id, models.HrAdvance.status == "active")
        .all()
    ):
        consumed = (
            db.query(func.coalesce(func.sum(models.HrPayslipLine.amount), 0))
            .filter(models.HrPayslipLine.advance_id == adv.id)
            .scalar()
        )
        advances_remaining += max(Decimal("0"), Decimal(adv.amount) - Decimal(consumed))

    total_due = (eosb_amount + unused_leave_amount - advances_remaining).quantize(Decimal("0.01"))
    row = models.HrSettlement(
        company_id=company_id,
        employee_id=emp.id,
        termination_date=emp.terminated_at,
        service_days=service_days,
        service_years=service_years,
        eosb_days=eosb_days,
        eosb_amount=eosb_amount,
        unused_leave_days=unused_leave_days,
        unused_leave_amount=unused_leave_amount,
        advances_remaining=advances_remaining,
        total_due=total_due,
        note=payload.note,
        created_by=user.id,
    )
    db.add(row)
    audit(db, user, "create", "hr_settlement", row, f"{emp.code} · EOSB {eosb_days} يوم = {eosb_amount} · صافي الاستحقاق {total_due}")  # type: ignore[union-attr]
    db.commit()
    db.refresh(row)
    return row


@router.post("/settlements/{settlement_id}/post", response_model=schemas.HrSettlementOut)
def post_settlement(
    settlement_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """ترحيل تسوية نهاية الخدمة على GL: مدين مصروف EOSB (5215) بالمستحق الكامل،
    دائن رواتب مستحقة (2140) — القيد مرة واحدة (status posted يمنع التكرار)."""
    from ...accounting import AccountingEngine, seed_default_coa

    company_id = db.info["company_id"]
    st = (
        db.query(models.HrSettlement)
        .filter(models.HrSettlement.company_id == company_id, models.HrSettlement.id == settlement_id)
        .one_or_none()
    )
    if st is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "التسوية غير موجودة")
    if st.status == "posted":  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_409_CONFLICT, f"التسوية مُرحّلة بالقيد #{st.journal_entry_id}")

    seed_default_coa(db, company_id)
    # حساب مصروف EOSB — يُنشأ تلقائياً للشركات المزروعة سابقاً (تحت 5200)
    eosb_acc = (
        db.query(models.ChartAccount)
        .filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "5215")
        .first()
    )
    if eosb_acc is None:
        parent = (
            db.query(models.ChartAccount)
            .filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "5200")
            .first()
        )
        eosb_acc = models.ChartAccount(
            company_id=company_id, code="5215", name="مكافأة نهاية خدمة (EOSB)",
            type="expense", is_group=False, parent_id=parent.id if parent else None,
        )
        db.add(eosb_acc)
        db.flush()
    payable = (
        db.query(models.ChartAccount)
        .filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == _PAYROLL_PAYABLE_CODE)
        .first()
    )
    if payable is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "حساب الرواتب المستحقة 2140 غير موجود")

    total_due = Decimal(str(st.total_due or 0))
    entry = AccountingEngine.create_entry(
        db=db, company_id=company_id, user_id=user.id,
        description=f"تسوية نهاية خدمة — موظف #{st.employee_id}",
        items=[
            {"account_id": eosb_acc.id, "debit": total_due, "credit": Decimal("0"), "notes": f"EOSB {st.eosb_days} يوم + إجازات {st.unused_leave_days} − سلف {st.advances_remaining}"},
            {"account_id": payable.id, "debit": Decimal("0"), "credit": total_due, "notes": "مستحقات موظف"},
        ],
        reference=f"HR-EOSB-{st.id}",
    )
    st.status = "posted"  # type: ignore[assignment]
    st.journal_entry_id = entry.id  # type: ignore[assignment]
    audit(db, user, "post", "hr_settlement", st, f"ترحيل تسوية #{st.id} — قيد #{entry.id} بمبلغ {total_due}")
    db.commit()
    db.refresh(st)
    return st


@router.post("/attendance/{attendance_id}/overtime-review", response_model=schemas.HrAttendanceOut)
def overtime_review(
    attendance_id: int,
    payload: schemas.HrOvertimeReview,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """مراجعة أوفر تايم: موافقة/رفض ساعات إضافية مسجلة (approved=True/False)."""
    att = (
        db.query(models.HrAttendance)
        .filter(models.HrAttendance.company_id == db.info["company_id"], models.HrAttendance.id == attendance_id)
        .one_or_none()
    )
    if att is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "سجل الحضور غير موجود")
    if int(att.overtime_minutes or 0) <= 0:  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "لا ساعات إضافية في هذا السجل")
    att.overtime_approved = payload.approved  # type: ignore[assignment]
    audit(db, user, "update", "hr_attendance", att,
          f"مراجعة أوفر تايم {att.overtime_minutes} دقيقة ({att.overtime_type}): {'موافقة' if payload.approved else 'رفض'}")
    db.commit()
    db.refresh(att)
    return att


@router.get("/settlements", response_model=List[schemas.HrSettlementOut])
def list_settlements(
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    return (
        db.query(models.HrSettlement)
        .filter(models.HrSettlement.company_id == db.info["company_id"])
        .order_by(models.HrSettlement.id.desc())
        .all()
    )


@router.get("/payroll-runs/{run_id}/wps.csv")
def download_wps(run_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    """ملف WPS (حماية الأجور) بصيغة CSV: رقم الموظف، الاسم، الهوية، IBAN، الصافي — مسيرات مُرحّلة فقط."""
    run = db.query(models.HrPayrollRun).filter(models.HrPayrollRun.company_id == db.info["company_id"], models.HrPayrollRun.id == run_id).one_or_none()
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "المسير غير موجود")
    if run.status != "posted":  # type: ignore[union-attr]
        raise HTTPException(status.HTTP_409_CONFLICT, "ملف WPS يتطلب مسيراً مُرحّلاً (قسائم نهائية)")

    company = db.get(models.Company, db.info["company_id"])
    slips = (
        db.query(models.HrPayslip)
        .filter(models.HrPayslip.run_id == run_id)
        .all()
    )
    employees = {e.id: e for e in db.query(models.HrEmployee).filter(models.HrEmployee.company_id == db.info["company_id"]).all()}

    import csv as _csv
    import io as _io

    buf = _io.StringIO()
    writer = _csv.writer(buf, quoting=_csv.QUOTE_MINIMAL)
    writer.writerow(["WPS", f"{run.year}-{int(run.month):02d}", company.name if company else ""])  # type: ignore[union-attr]
    writer.writerow(["EMP_CODE", "EMP_NAME", "NATIONAL_ID", "BANK_IBAN", "NET_AMOUNT"])
    for slip in sorted(slips, key=lambda s: employees.get(s.employee_id).code if employees.get(s.employee_id) else ""):
        emp = employees.get(slip.employee_id)
        if emp is None:
            continue
        writer.writerow([
            emp.code,
            emp.full_name,
            emp.national_id or "",
            (emp.bank_account or "").replace(" ", ""),
            f"{slip.net_pay:.2f}",
        ])
    total = sum(Decimal(s.net_pay) for s in slips)
    writer.writerow(["TOTAL", "", "", "", f"{total:.2f}"])

    content = _io.BytesIO(buf.getvalue().encode("utf-8-sig"))  # BOM لفتح عربي سايم في Excel
    filename = f"wps-{run.year}-{int(run.month):02d}.csv"
    return Response(
        content=content.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
