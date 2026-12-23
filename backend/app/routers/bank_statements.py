"""المطابقة البنكية: استيراد كشف حساب البنك (CSV) ومطابقة سطوره مع سندات القبض والصرف.

CSV المتوقع (رؤوس إنجليزية أو عربية): date,tarikh / description,وصف / amount,مبلغ (موجب = داخِل، سالب = خارج) / reference اختياري.
المطابقة اليدوية تتحقق من تطابق المبلغ (±0.01) مع السند ومن أن السند على نفس البنك.
الملخص يقارن صافي الكشف المستورد مع رصيد حساب البنك في الدفاتر."""
import csv
import io
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy.orm import Session

from .. import import_jobs, models, schemas
from ..audit import audit
from ..database import get_db
from ..deps import get_current_user, require_manager

router = APIRouter(prefix="/banks/{bank_id}/statements", tags=["bank reconciliation"], dependencies=[Depends(get_current_user)])

_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d")


def _bank_in_company(db: Session, bank_id: int) -> models.Bank:
    bank = db.query(models.Bank).filter(
        models.Bank.id == bank_id, models.Bank.company_id == db.info["company_id"]
    ).first()
    if bank is None:
        raise HTTPException(404, "البنك غير موجود")
    return bank


def _line(db: Session, bank_id: int, line_id: int) -> models.BankStatementLine:
    line = db.query(models.BankStatementLine).filter(
        models.BankStatementLine.id == line_id,
        models.BankStatementLine.bank_id == bank_id,
        models.BankStatementLine.company_id == db.info["company_id"],
    ).with_for_update().first()
    if line is None:
        raise HTTPException(404, "سطر الكشف غير موجود")
    if line.posted_in_entry_id is not None:
        raise HTTPException(409, "السطر مُرحّل بقيد تسوية ولا يمكن تغييره")
    return line


def _direction_matches(line, payment):
    return (line.amount > 0 and payment.kind == "receipt") or (line.amount < 0 and payment.kind == "payment")


def _out(line: models.BankStatementLine) -> schemas.BankStatementLineOut:
    out = schemas.BankStatementLineOut.model_validate(line)
    out.matched_payment_reference = line.payment.reference if line.payment else None
    return out


@router.get("", response_model=List[schemas.BankStatementLineOut])
def list_lines(
    bank_id: int,
    unmatched_only: bool = False,
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
):
    q = db.query(models.BankStatementLine).filter(
        models.BankStatementLine.company_id == db.info["company_id"],
        models.BankStatementLine.bank_id == bank_id,
    )
    if unmatched_only:
        q = q.filter(models.BankStatementLine.matched_payment_id.is_(None), models.BankStatementLine.posted_in_entry_id.is_(None))
    return [_out(l) for l in q.order_by(models.BankStatementLine.value_date, models.BankStatementLine.id).all()]


def _read_statement_rows(content: bytes, filename: str) -> list:
    """قراءة صفوف الكشف من CSV أو Excel (xlsx) إلى قوائم dict موحّدة."""
    fname = (filename or "").lower()
    if fname.endswith(".xlsx"):
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
        ws = wb.active
        it = ws.iter_rows(values_only=True)
        headers = [str(h or "").strip() for h in next(it, [])]
        rows: list = []
        for values in it:
            if all(v is None for v in values):
                continue
            rows.append({headers[i]: values[i] for i in range(min(len(headers), len(values)))})
        wb.close()
        return rows
    text = content.decode("utf-8-sig", errors="replace")
    return list(csv.DictReader(io.StringIO(text)))


def _import_statement_bytes(
    content: bytes,
    filename: str,
    bank: models.Bank,
    db: Session,
    user: models.User,
    preview: bool = False,
    progress=None,
) -> dict:
    """المشترك بين الاستيراد المتزامن والخلفي: فحص صحة الصفوف وكشف التداخل قبل أي كتابة.

    التداخل يُكشف في اتجاهين: نفس التاريخ/المبلغ/الوصف مرتين داخل الملف، أو سطر بنفس
    البصمة موجود مسبقًا في كشف نفس البنك (إعادة رفع نفس الكشف لا تكرر سطوره).
    المكرر لا يُكتب أبدًا ويُبلَّغ عنه بالمِعَدّاد. المعاينة (preview) لا تكتب شيئًا.
    """
    rows = _read_statement_rows(content, filename)
    if not rows:
        raise HTTPException(422, "الملف فارغ أو بلا صفوف")
    company_id = db.info["company_id"]

    def pick(row: dict, names: List[str]) -> Optional[str]:
        for n in names:
            if n in row and str(row[n] or "").strip():
                return str(row[n]).strip()
        return None

    existing_keys = {
        (r.value_date, str(r.amount), (r.description or "")[:500])
        for r in db.query(models.BankStatementLine.value_date, models.BankStatementLine.amount, models.BankStatementLine.description).filter(
            models.BankStatementLine.company_id == company_id,
            models.BankStatementLine.bank_id == bank.id,
        ).all()
    }

    parsed: List[dict] = []
    errors: List[str] = []
    duplicate_notes: List[str] = []
    duplicates = 0
    seen_in_file: set = set()
    total = len(rows)
    for idx, row in enumerate(rows, start=2):
        raw_date = pick(row, ["date", "tarikh", "التاريخ"])
        raw_desc = pick(row, ["description", "وصف", "details"])
        raw_amount = pick(row, ["amount", "مبلغ", "قيمة"])
        raw_ref = pick(row, ["reference", "مرجع", "ref"])
        if raw_date is None and raw_amount is None:
            continue  # صف فارغ
        try:
            if raw_date is None:
                raise ValueError("التاريخ مفقود")
            d = None
            for fmt in _DATE_FORMATS:
                try:
                    d = datetime.strptime(raw_date, fmt).date()
                    break
                except ValueError:
                    continue
            if d is None:
                raise ValueError(f"صيغة تاريخ غير معروفة: {raw_date}")
            amount = Decimal(str(raw_amount).replace(",", "")) if raw_amount else None
            if amount is None or amount == 0:
                raise ValueError("المبلغ مفقود أو صفر")
        except (ValueError, InvalidOperation) as exc:
            errors.append(f"سطر {idx}: {exc}")
            continue
        amount = amount.quantize(Decimal("0.01"))
        desc = (raw_desc or "")[:500]
        key = (d, str(amount), desc)
        if key in seen_in_file:
            duplicates += 1
            duplicate_notes.append(f"سطر {idx}: مكرر داخل الملف — نفس التاريخ والمبلغ والوصف في سطر سابق، لن يُستورد")
            continue
        if key in existing_keys:
            duplicates += 1
            duplicate_notes.append(f"سطر {idx}: موجود مسبقًا في كشف «{bank.name}» (نفس التاريخ والمبلغ والوصف) — سيُتخطى لمنع التكرار")
            continue
        seen_in_file.add(key)
        parsed.append({"row": idx, "date": d, "desc": desc, "amount": amount, "ref": raw_ref})
        if progress is not None and len(parsed) % 50 == 0:
            progress(len(parsed), total, "parse")

    sample = [
        {
            "row": p["row"],
            "date": p["date"].isoformat(),
            "description": p["desc"][:60],
            "amount": float(p["amount"]),
            "result": "سيُضاف",
        }
        for p in parsed[:8]
    ]
    if preview:
        return {
            "preview": True, "rows": total, "will_create": len(parsed),
            "created": 0, "updated": 0, "duplicates": duplicates,
            "errors": errors[:200], "duplicate_notes": duplicate_notes[:200], "sample": sample,
        }

    created = 0
    for p in parsed:
        db.add(models.BankStatementLine(
            company_id=company_id,
            bank_id=bank.id,
            value_date=p["date"],
            description=p["desc"],
            amount=p["amount"],
            reference=p["ref"][:200] if p["ref"] else None,
            imported_by=user.id,
        ))
        created += 1
        if progress is not None and created % 50 == 0:
            progress(created, len(parsed), "apply")
    db.commit()
    audit(db, user, "import", "bank_statement", bank.id,
          f"استيراد كشف «{bank.name}»: {created} سطر · {duplicates} مكرر متجاهل · {len(errors)} خطأ")
    if errors and not created:
        raise HTTPException(422, "; ".join(errors[:5]))
    return {
        "preview": False, "rows": total, "created": created, "updated": 0,
        "duplicates": duplicates, "errors": errors[:200],
        "duplicate_notes": duplicate_notes[:200], "sample": sample,
    }


@router.post("/import")
async def import_statement(
    bank_id: int,
    file: UploadFile = File(...),
    preview: bool = False,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """استيراد كشف بنك CSV/Excel: date/tarikh · description/وصف · amount/مبلغ · reference اختياري.
    preview=True يفحص الصفوف والتداخل بلا كتابة."""
    bank = _bank_in_company(db, bank_id)
    content = await file.read()
    return _import_statement_bytes(content, file.filename or "", bank, db, user, preview=preview)


@router.post("/import/jobs", status_code=202)
async def start_statement_import_job(
    bank_id: int,
    file: UploadFile = File(...),
    preview: bool = Form(False),
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """استيراد كشف بنك كخلفية مع عدّاد تقدم؛ الاستعلام عبر GET …/import/jobs/{job_id}."""
    bank = _bank_in_company(db, bank_id)
    content = await file.read()
    if len(content) < 2:
        raise HTTPException(422, "الملف فارغ")
    tenant = dict(db.info)
    new_session = import_jobs.factory_for(db)
    job_id = import_jobs.create_job(
        company_id=db.info["company_id"],
        user_id=user.id,
        mode="preview" if preview else "apply",
        label="bank_statement",
    )
    bank_id_val = bank.id
    uid = user.id
    role = getattr(user, "_company_role", None) or user.role

    def _work():
        session = new_session()
        try:
            session.info.update(tenant)
            job_bank = session.get(models.Bank, bank_id_val)
            if job_bank is None or job_bank.company_id != tenant.get("company_id"):
                raise HTTPException(404, "البنك غير موجود")
            job_user = session.get(models.User, uid)
            if job_user is None:
                raise HTTPException(401, "المستخدم غير موجود")
            if role:
                job_user._company_role = role  # type: ignore[attr-defined]
            return _import_statement_bytes(
                content, file.filename or "", job_bank, session, job_user,
                preview=preview,
                progress=import_jobs.Progress(job_id, mode="preview" if preview else "apply"),
            )
        finally:
            session.close()

    import_jobs.run_job(job_id, _work)
    return {"job_id": job_id, "mode": "preview" if preview else "apply"}


@router.get("/import/jobs/{job_id}")
def statement_import_job_status(job_id: str, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    try:
        return import_jobs.snapshot(job_id, company_id=db.info["company_id"], user_id=user.id)
    except import_jobs.JobNotFound:
        raise HTTPException(404, "مهمة الاستيراد غير موجودة أو انتهت صلاحيتها") from None


@router.post("/{line_id}/match", response_model=schemas.BankStatementLineOut)
def match_line(
    bank_id: int,
    line_id: int,
    payload: schemas.BankStatementMatchIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """مطابقة سطر كشف مع سند (amount=None للفك)."""
    line = _line(db, bank_id, line_id)
    if payload.payment_id is None:
        line.matched_payment_id = None
        audit(db, user, "update", "bank_statement", line.id, f"فك مطابقة سطر {line.id}")
        db.commit()
        return _out(line)
    payment = db.query(models.Payment).filter(
        models.Payment.id == payload.payment_id,
        models.Payment.company_id == db.info["company_id"],
    ).with_for_update().first()
    if payment is None:
        raise HTTPException(404, "السند غير موجود")
    if payment.bank_id != bank_id:
        raise HTTPException(422, "السند ليس على نفس البنك")
    already = db.query(models.BankStatementLine).filter(
        models.BankStatementLine.matched_payment_id == payment.id
    ).first()
    if already is not None:
        raise HTTPException(409, f"السند مطابق مسبقًا لسطر الكشف #{already.id}")
    if payment.status != "posted" or not _direction_matches(line, payment):
        raise HTTPException(422, "يلزم سند مرحّل بنفس اتجاه حركة البنك")
    if abs(Decimal(str(payment.amount)) - abs(Decimal(str(line.amount)))) > Decimal("0.01"):
        raise HTTPException(422, f"المبلغ لا يطابق: سند {payment.amount} ↔ كشف {line.amount}")
    line.matched_payment_id = payment.id
    audit(db, user, "update", "bank_statement", line.id, f"مطابقة سطر {line.id} مع سند {payment.id}")
    db.commit()
    return _out(line)


@router.post("/auto-match")
def auto_match(
    bank_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """مطابقة آلية: كل سطر غير مطابق يُقابَل بالسند الفريد المطابق له
    (نفس البنك · نفس المبلغ ±0.01 · غير مطابق لسطر آخر · التاريخ ضمن نافذة 30 يومًا قبل/5 بعد).
    السندات المرشحة المتعددة (الغموض) تُتخطى."""
    from datetime import timedelta
    bank = _bank_in_company(db, bank_id)
    company_id = db.info["company_id"]
    unmatched = db.query(models.BankStatementLine).filter(
        models.BankStatementLine.company_id == company_id,
        models.BankStatementLine.bank_id == bank_id,
        models.BankStatementLine.matched_payment_id.is_(None),
        models.BankStatementLine.posted_in_entry_id.is_(None),
    ).order_by(models.BankStatementLine.id).with_for_update().all()
    taken = {row.matched_payment_id for row in db.query(models.BankStatementLine).filter(
        models.BankStatementLine.company_id == company_id,
        models.BankStatementLine.bank_id == bank_id,
        models.BankStatementLine.matched_payment_id.isnot(None),
    ).all() if row.matched_payment_id}
    payments = db.query(models.Payment).filter(
        models.Payment.company_id == company_id,
        models.Payment.bank_id == bank_id,
        models.Payment.status == "posted",
    ).all()
    matched = 0
    skipped_ambiguous = 0
    from collections import Counter
    uses = Counter()
    possible = {}
    for line in unmatched:
        lo = line.value_date - timedelta(days=30)
        hi = line.value_date + timedelta(days=5)
        candidates = [
            p for p in payments
            if p.id not in taken and _direction_matches(line, p)
            and p.paid_on is not None and lo <= p.paid_on <= hi
            and abs(Decimal(str(p.amount)) - abs(Decimal(str(line.amount)))) <= Decimal("0.01")
        ]
        uses.update(p.id for p in candidates)
        possible[line.id] = candidates
    for line in unmatched:
        candidates = possible[line.id]
        if len(candidates) == 1 and uses[candidates[0].id] == 1:
            line.matched_payment_id = candidates[0].id  # type: ignore
            taken.add(candidates[0].id)  # type: ignore
            matched += 1
        elif candidates:
            skipped_ambiguous += 1
    audit(db, user, "update", "bank_statement", bank.id,
          f"مطابقة آلية «{bank.name}»: {matched} مطابق · {skipped_ambiguous} غامض · {len(unmatched) - matched - skipped_ambiguous} بلا مرشح")
    db.commit()
    return {"matched": matched, "ambiguous": skipped_ambiguous, "unmatched_left": len(unmatched) - matched - skipped_ambiguous}


@router.get("/summary", response_model=schemas.BankReconciliationSummary)
def reconciliation_summary(bank_id: int, db: Session = Depends(get_db), _: models.User = Depends(get_current_user)):
    """ملخص المطابقة: صافي الكشف مقابل رصيد البنك الدفتري والفرق."""
    bank = _bank_in_company(db, bank_id)
    lines = db.query(models.BankStatementLine).filter(
        models.BankStatementLine.company_id == db.info["company_id"],
        models.BankStatementLine.bank_id == bank_id,
    ).all()
    statement_balance = sum((Decimal(str(l.amount)) for l in lines), Decimal("0"))
    matched_total = sum((Decimal(str(l.amount)) for l in lines if l.matched_payment_id), Decimal("0"))
    ledger_balance = Decimal("0")
    if bank.chart_account_id:
        acc = db.query(models.ChartAccount).filter(models.ChartAccount.id == bank.chart_account_id).first()
        ledger_balance = Decimal(str(acc.balance or 0)) if acc else Decimal("0")
    return schemas.BankReconciliationSummary(
        bank_id=bank.id,
        statement_balance=statement_balance.quantize(Decimal("0.01")),
        ledger_balance=ledger_balance.quantize(Decimal("0.01")),
        matched_total=matched_total.quantize(Decimal("0.01")),
        unmatched_count=sum(1 for l in lines if not l.matched_payment_id and l.posted_in_entry_id is None),
        difference=(statement_balance - ledger_balance).quantize(Decimal("0.01")),
    )


@router.delete("/{line_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_line(
    bank_id: int,
    line_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    line = _line(db, bank_id, line_id)
    audit(db, user, "delete", "bank_statement", line.id, f"سطر {line.value_date} {line.amount}")
    db.delete(line)
    db.commit()
    return None

@router.post("/post-unmatched")
def post_unmatched(
    bank_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(require_manager),
):
    """ترحيل الفروق: كل سطر غير مطابق وغير مُرحَّل يُرحَّل قيدًا مستقلاً —
    داخل للبنك: مدين حساب البنك / دائن فروق 5600 · خارج: العكس.
    يُوسم السطر بـposted_in_entry_id — لا ترحيل مزدوج."""
    from ..accounting import AccountingEngine, seed_default_coa

    company_id = db.info["company_id"]
    bank = db.get(models.Bank, bank_id)
    if bank is None or bank.company_id != company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bank not found")
    if bank.chart_account_id is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "لا يوجد حساب محاسبي مرتبط بالبنك")
    seed_default_coa(db, company_id)
    variance = (
        db.query(models.ChartAccount)
        .filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == "5600")
        .first()
    )
    if variance is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "حساب الفروق 5600 غير موجود في شجرة الحسابات")

    lines = (
        db.query(models.BankStatementLine)
        .filter(
            models.BankStatementLine.company_id == company_id,
            models.BankStatementLine.bank_id == bank_id,
            models.BankStatementLine.matched_payment_id.is_(None),
            models.BankStatementLine.posted_in_entry_id.is_(None),
        )
        .order_by(models.BankStatementLine.id)
        .with_for_update()
        .all()
    )
    lines.sort(key=lambda row: (row.value_date, row.id))
    if not lines:
        return {"posted": 0, "entry_ids": [], "message": "لا فروق غير مُرحَّلة — الكشف متطابق"}

    entry_ids = []
    for line in lines:
        amount = Decimal(str(line.amount))
        if amount > 0:
            items = [
                {"account_id": bank.chart_account_id, "debit": amount, "credit": 0},
                {"account_id": variance.id, "debit": 0, "credit": amount},
            ]
        else:
            items = [
                {"account_id": variance.id, "debit": -amount, "credit": 0},
                {"account_id": bank.chart_account_id, "debit": 0, "credit": -amount},
            ]
        entry = AccountingEngine.create_entry(
            db=db, company_id=company_id, user_id=user.id,
            description=f"تسوية كشف بنكي {bank.name} — {line.description[:80]}",
            items=items,
            reference=f"BNKREC-{line.id}",
            date=line.value_date,
        )
        line.posted_in_entry_id = entry.id  # type: ignore[assignment]
        entry_ids.append(entry.id)

    audit(db, user, "post", "bank_statement", bank_id, f"ترحيل {len(lines)} سطر فروق — قيود {entry_ids[:5]}…")
    db.commit()
    return {"posted": len(lines), "entry_ids": entry_ids, "message": f"رُحّل {len(lines)} سطر كقيود تسوية"}
