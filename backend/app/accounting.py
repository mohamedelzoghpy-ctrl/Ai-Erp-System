from typing import List, Optional
from datetime import date as _date, datetime
from decimal import Decimal
from fastapi import HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import func
from . import models, schemas
from .audit import audit
from .codegen import unique_code


def local_today() -> _date:
    """اليوم حسب توقيت التشغيل المحلي (نفس مرجع LOCAL_TZ في exports — بوابة التراخيص)."""
    try:
        from .exports import LOCAL_TZ
        return datetime.now(LOCAL_TZ).date()
    except Exception:
        return _date.today()


def ensure_fiscal_open(db: Session, company_id: int, entry_date: _date) -> None:
    """ترحيل في فترة مقفولة ممنوع → 409.

    يفحص:
    1) تاريخ قفل الحسابات للشركة (accounting_lock_date)
    2) السنة المالية المقفولة
    3) الشهر المالي المقفول"""
    comp_lock = db.query(models.Company.accounting_lock_date).filter(models.Company.id == company_id).scalar()
    if comp_lock is not None and entry_date <= comp_lock:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"الفترة مقفولة حتى {comp_lock} — لا يمكن الترحيل بتاريخ {entry_date}",
        )
    closed = db.query(models.FiscalYear).filter(
        models.FiscalYear.company_id == company_id,
        models.FiscalYear.is_closed.is_(True),
        models.FiscalYear.start_date <= entry_date,
        models.FiscalYear.end_date >= entry_date,
    ).first()
    if closed is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"السنة المالية «{closed.name}» مقفولة — لا يمكن الترحيل بتاريخ {entry_date}",
        )
    closed_period = db.query(models.FiscalPeriod).filter(
        models.FiscalPeriod.company_id == company_id,
        models.FiscalPeriod.is_closed.is_(True),
        models.FiscalPeriod.start_date <= entry_date,
        models.FiscalPeriod.end_date >= entry_date,
    ).first()
    if closed_period is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"الشهر المالي «{closed_period.name}» مقفول — لا يمكن الترحيل بتاريخ {entry_date}",
        )


# أكواد حسابات ضريبة القيمة المضافة (تُستخدم في الطلبات والنقاط البيع والتقارير)
VAT_OUTPUT_CODE = "2130"  # ضريبة القيمة المضافة (مخرجات) — خصوم
VAT_INPUT_CODE = "1145"   # ضريبة القيمة المضافة على المشتريات (مدخلات) — أصول قابلة للاسترداد


def postable_account(db: Session, company_id: int, account_id: int) -> "models.ChartAccount":
    """حساب قابل للترحيل: موجود، ضمن الشركة، وليس حسابًا مجموعيًا (رأس شجرة).

    نقطة الدفاع المركزية لكل مسارات القيود — تغلق باب الترحيل على حسابات
    مجموعة أو حسابات تابعة لشركة أخرى."""
    acc = (
        db.query(models.ChartAccount)
        .filter(models.ChartAccount.id == account_id, models.ChartAccount.company_id == company_id)
        .first()
    )
    if acc is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"الحساب {account_id} غير موجود ضمن هذه الشركة",
        )
    if acc.is_group:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"لا يمكن الترحيل على حساب مجموعي «{acc.code} — {acc.name}» — اختر حسابًا فرعيًا",
        )
    return acc


def seed_default_cost_centers(db, company_id: int) -> int:
    existing = db.query(models.CostCenter).filter(models.CostCenter.company_id == company_id).count()
    if existing:
        return 0
    cc = models.CostCenter(company_id=company_id, code="CC-GEN", name="عام (General)", is_active=True)
    db.add(cc)
    db.flush()
    # بلا commit هنا — البذرة جزء من معاملة المستدعي (قاعدة الذرية: endpoint واحد commit واحد)
    return 1


def _default_cost_center_id(db: Session, company_id: int) -> Optional[int]:
    """مركز التكلفة العام للشركة (CC-GEN) — يُبذر lazyًا ويُستخدم للترحيل الآلي."""
    seed_default_cost_centers(db, company_id)
    return (
        db.query(models.CostCenter.id)
        .filter(models.CostCenter.company_id == company_id)
        .order_by(models.CostCenter.id)
        .limit(1)
        .scalar()
    )


def _enforce_budgets(db: Session, company_id: int, entry_date, items: List[dict], exclude_entry_id: Optional[int] = None) -> None:
    """تنفيذ الموازنة عند الترحيل حسب companies.budget_enforcement (تدقيق 2026-11-18).

    off: لا شيء (الموازنة تقرير فقط — السلوك التاريخي) ·
    warn: تسجيل تحذير في السجل مع استمرار الترحيل ·
    hard: رفع 409 يمنع القيد المتجاوز (كل الفحوصات قبل الأرصدة — ذرية مع باقي المعاملة).

    الإشارة المالية: فعلي المصروف = مدين − دائن، وفعلي الإيراد = دائن − مدين
    (نفس دلالة تقرير الموازنة في budgets.py).
    """
    mode = (
        db.query(models.Company.budget_enforcement)
        .filter(models.Company.id == company_id)
        .scalar()
    ) or "off"
    if mode not in ("warn", "hard") or not entry_date:
        return
    budget = (
        db.query(models.Budget)
        .filter(models.Budget.company_id == company_id, models.Budget.year == entry_date.year)
        .first()
    )
    if budget is None:
        return

    acc_ids = list({item["account_id"] for item in items})
    lines = (
        db.query(models.BudgetLine.account_id, models.BudgetLine.month, models.BudgetLine.amount, models.ChartAccount.code, models.ChartAccount.name, models.ChartAccount.type)
        .join(models.ChartAccount, models.ChartAccount.id == models.BudgetLine.account_id)
        .filter(
            models.BudgetLine.budget_id == budget.id,
            models.BudgetLine.month == entry_date.month,
            models.BudgetLine.account_id.in_(acc_ids),
        )
        .all()
    )
    if not lines:
        return

    # الفعلي القائم لهذا الشهر (قيود مرحّلة فقط — تطابق تقرير الموازنة)
    JE, JI = models.JournalEntry, models.JournalItem
    from sqlalchemy import extract
    rows = (
        db.query(JI.account_id, func.coalesce(func.sum(JI.debit), 0), func.coalesce(func.sum(JI.credit), 0))
        .join(JE, JE.id == JI.entry_id)
        .filter(
            JE.company_id == company_id,
            JE.status == "posted",
            extract("year", JE.date) == entry_date.year,
            extract("month", JE.date) == entry_date.month,
            JI.account_id.in_([l.account_id for l in lines]),
        )
        .group_by(JI.account_id)
        .all()
    )
    # القيد الحالي مُدخل بالجلسة (flushed) ويظهر في الفعلي أعلاه — نطرح فعليه لتجنب العد المزدوج
    base_actual = {
        acc_id: (Decimal(str(debit)) - Decimal(str(credit)))
        for acc_id, debit, credit in rows
    }
    if exclude_entry_id:
        current_rows = (
            db.query(JI.account_id, func.coalesce(func.sum(JI.debit), 0), func.coalesce(func.sum(JI.credit), 0))
            .filter(JI.entry_id == exclude_entry_id)
            .group_by(JI.account_id)
            .all()
        )
        for acc_id, debit, credit in current_rows:
            base_actual[acc_id] = base_actual.get(acc_id, Decimal("0")) - (Decimal(str(debit)) - Decimal(str(credit)))

    violations: List[str] = []
    for line in lines:
        budget_amount = Decimal(str(line.amount))
        new_delta = sum(
            (Decimal(str(it.get("debit", 0))) - Decimal(str(it.get("credit", 0))))
            for it in items if it["account_id"] == line.account_id
        )
        base = base_actual.get(line.account_id, Decimal("0"))
        if line.type == "expense":
            projected = base + new_delta
        else:  # revenue: الإشارة معكوسة
            projected = -(base + new_delta)
        if projected > budget_amount:
            violations.append(
                f"«{line.code} — {line.name}»: المخطط {budget_amount} · المتوقع بعد القيد {projected.quantize(Decimal('0.01'))}"
            )

    if not violations:
        return
    detail = " · ".join(violations)
    if mode == "hard":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"تجاوز الموازنة ({entry_date.year}-{int(entry_date.month):02d}): {detail} — ارفع الموازنة أو غيّر وضع التنفيذ",
        )
    # warn
    import logging
    logging.getLogger(__name__).warning(
        "budget warning (company %s, %s-%02d): %s", company_id, entry_date.year, entry_date.month, detail
    )


def seed_default_fiscal_year(db, company_id: int) -> int:
    existing = db.query(models.FiscalYear).filter(models.FiscalYear.company_id == company_id).count()
    if existing:
        return 0
    from datetime import date
    today = date.today()
    fy = models.FiscalYear(
        company_id=company_id,
        name=f"FY {today.year}",
        start_date=date(today.year, 1, 1),
        end_date=date(today.year, 12, 31),
        is_closed=False,
    )
    db.add(fy)
    db.flush()
    # بلا commit هنا — البذرة جزء من معاملة المستدعي (قاعدة الذرية: endpoint واحد commit واحد)
    return 1


def ensure_company_coa(db, company_id: int) -> None:
    """Seed the default CoA for a company if it has none (lazy)."""
    if company_id is None:
        return
    seed_default_coa(db, company_id)


def link_safe_coa(db, safe: "models.Safe", company_id: int) -> None:
    if safe.chart_account_id:
        return
    seed_default_coa(db, company_id)
    parent = db.query(models.ChartAccount).filter(
        models.ChartAccount.company_id == company_id, models.ChartAccount.code.in_(("1011", "1111"))
    ).order_by(models.ChartAccount.code).first()
    if parent is None:
        return
    acc = models.ChartAccount(
        company_id=company_id,
        code=unique_code(db, models.ChartAccount, company_id, safe.name, "CASH", max_length=50),
        name=f"Safe: {safe.name}",
        type="asset",
        parent_id=parent.id,
        is_group=False,
        balance=safe.balance or 0,
        is_active=safe.is_active,
    )
    db.add(acc)
    db.flush()
    safe.chart_account_id = acc.id


def link_bank_coa(db, bank: "models.Bank", company_id: int) -> None:
    if bank.chart_account_id:
        return
    seed_default_coa(db, company_id)
    parent = db.query(models.ChartAccount).filter(
        models.ChartAccount.company_id == company_id, models.ChartAccount.code.in_(("1010", "1112"))
    ).order_by(models.ChartAccount.code.desc()).first()
    if parent is None:
        return
    acc = models.ChartAccount(
        company_id=company_id,
        code=unique_code(db, models.ChartAccount, company_id, bank.name, "BANK", max_length=50),
        name=f"Bank: {bank.name}",
        type="asset",
        parent_id=parent.id,
        is_group=False,
        balance=bank.balance or 0,
        is_active=bank.is_active,
    )
    db.add(acc)
    db.flush()
    bank.chart_account_id = acc.id


def link_party_coa(db, party: "models.Supplier | models.Customer", company_id: int, is_customer: bool) -> None:
    if party.chart_account_id:
        return
    seed_default_coa(db, company_id)
    code = "1120" if is_customer else "2110"  # ذمم العملاء / ذمم الموردين — حسب شجرة الحسابات الحالية
    acc = db.query(models.ChartAccount).filter(
        models.ChartAccount.company_id == company_id, models.ChartAccount.code == code
    ).first()
    if acc is not None:
        party.chart_account_id = acc.id

# ---- فروقات المخزون: كل حركة كمية خارج المستندات (تسوية/جرد/هالك/استيراد) يجب أن تلمس الدفاتر ----
# (تدقيق 2026-11-18: كانت تسويات المخزون تغيّر الفعلي دون قيد — انفصال رصيد 1101 عن التقييم)
INVENTORY_ACCOUNT_CODE = "1101"          # المخزون
STOCK_VARIANCE_ACCOUNT_CODE = "5295"     # فروقات الجرد والمخزون (مصروف/عير)
OPENING_BALANCE_ACCOUNT_CODE = "3900"    # أرصدة افتتاحية (حقوق ملكية) — مقعد أرصدة بداية المدة


def _leaf_account_by_code(db, company_id: int, code: str) -> Optional["models.ChartAccount"]:
    return (
        db.query(models.ChartAccount)
        .filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == code)
        .first()
    )


def stock_movement_value(product: "models.Product", qty_delta) -> Decimal:
    """القيمة المحاسبية لحركة مخزون: الكمية (3 منازل) × تكلفة المنتج الحالية (لقطة عند الحركة)."""
    qty = Decimal(str(qty_delta)).quantize(Decimal("0.001"))
    cost = Decimal(str(product.cost_price or 0))
    return (qty * cost).quantize(Decimal("0.01"))


def post_inventory_value_change(
    db: Session,
    company_id: int,
    user_id: Optional[int],
    value_delta: Decimal,
    counter_code: str,
    reference: str,
    description: str,
    date=None,
) -> Optional["models.JournalEntry"]:
    """ترحيل تغيّر قيمة مخزون على الدفاتر عبر المحرك (بلا commit — جزء من معاملة المستدعي).

    value_delta > 0: مدين المخزون 1101 / دائن الحساب المقعد (counter_code)
    value_delta < 0: مدين الحساب المقعد / دائن المخزون 1101
    المقعد إما فروقات الجرد 5295 (تسويات/هالك) أو أرصدة افتتاحية 3900 (حقوق ملكية).
    القيمة صفر (كمية بلا تكلفة) → بلا قيد.
    """
    value = Decimal(str(value_delta)).quantize(Decimal("0.01"))
    if value == 0:
        return None
    seed_default_coa(db, company_id)
    inv = _leaf_account_by_code(db, company_id, INVENTORY_ACCOUNT_CODE)
    counter = _leaf_account_by_code(db, company_id, counter_code)
    if inv is None or counter is None or inv.is_group or counter.is_group:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"حسابات قيد المخزون (1101/{counter_code}) غير موجودة أو مجموعية — هيّئ شجرة الحسابات أولًا",
        )
    if value > 0:
        items: List[dict] = [
            {"account_id": inv.id, "debit": value, "credit": Decimal("0"), "notes": description},
            {"account_id": counter.id, "debit": Decimal("0"), "credit": value, "notes": description},
        ]
    else:
        items = [
            {"account_id": counter.id, "debit": -value, "credit": Decimal("0"), "notes": description},
            {"account_id": inv.id, "debit": Decimal("0"), "credit": -value, "notes": description},
        ]
    return AccountingEngine.create_entry(
        db=db, company_id=company_id, user_id=user_id,
        description=description, items=items, reference=reference, date=date,
    )


def post_stock_variance(
    db: Session,
    company_id: int,
    user_id: Optional[int],
    value_delta: Decimal,
    reference: str,
    description: str,
    date=None,
) -> Optional["models.JournalEntry"]:
    """ترحيل فرق قيمة مخزون (تسوية/جرد/هالك) — المقعد فروقات الجرد 5295."""
    return post_inventory_value_change(
        db, company_id, user_id, value_delta,
        counter_code=STOCK_VARIANCE_ACCOUNT_CODE,
        reference=reference, description=description, date=date,
    )


def post_opening_stock(
    db: Session,
    company_id: int,
    user_id: Optional[int],
    value_delta: Decimal,
    reference: str,
    description: str,
    date=None,
) -> Optional["models.JournalEntry"]:
    """ترحيل رصيد مخزون افتتاحي (استيراد/تراجع) مقابل حقوق الأرصدة الافتتاحية 3900."""
    return post_inventory_value_change(
        db, company_id, user_id, value_delta,
        counter_code=OPENING_BALANCE_ACCOUNT_CODE,
        reference=reference, description=description, date=date,
    )


class AccountingEngine:
    """
    Core accounting logic for MOZAD ERP.
    Handles double-entry journal entries and balance roll-ups.
    """

    @staticmethod
    def create_entry(
        db: Session,
        company_id: int,
        user_id: Optional[int],
        description: str,
        items: List[dict],
        reference: Optional[str] = None,
        date = None,
        status: str = "posted",
        strict_cost_center: bool = False,
    ):
        """
        Creates a balanced journal entry. With status="pending_approval" the rows are
        created but account balances are NOT touched until approve_entry runs.
        items: List of { "account_id": int, "debit": Decimal, "credit": Decimal, "cost_center_id": int, "notes": str }
        """
        # توحيد التاريخ: نص ISO → date (SQLite يرفض النصوص؛ Postgres يقبلها بالتحويل الضمني فقط)
        if isinstance(date, str):
            date = _date.fromisoformat(date)
        if date is None:
            date = local_today()
        ensure_fiscal_open(db, company_id, date)

        # Validate balance up front — تطبيع الأنواع: القيم قد تأتي نصوصًا من JSON (القيود المتكررة)
        for item in items:
            item["debit"] = Decimal(str(item.get("debit") or 0))
            item["credit"] = Decimal(str(item.get("credit") or 0))
            if item["debit"] > 0 and item["credit"] > 0:
                # البند بطرف واحد إلزاميًا — محروس أيضًا بـCHECK على مستوى القاعدة (acc2026111401)
                raise ValueError(
                    f"Journal item carries both debit and credit: {item.get('notes') or item.get('account_id')} — "
                    "split it into two items"
                )
        total_debit = sum((item.get("debit", Decimal("0")) for item in items), Decimal("0"))
        total_credit = sum((item.get("credit", Decimal("0")) for item in items), Decimal("0"))
        if total_debit != total_credit:
            raise ValueError(f"Journal entry must balance. Debit ({total_debit}) != Credit ({total_credit})")

        # 1. Create the Journal Entry
        db_entry = models.JournalEntry(
            company_id=company_id,
            created_by=user_id,
            description=description,
            reference=reference,
            date=date,
            status=status,
        )
        db.add(db_entry)
        db.flush() # Get entry.id

        # 2. Create Journal Items and update account balances
        for item in items:
            # حسابات المجموعة والحسابات الأجنبية عن الشركة تُرفض مركزيًا هنا
            acc = postable_account(db, company_id, item["account_id"])
            if (acc.requires_cost_center or acc.type == "expense") and not item.get("cost_center_id"):
                # نتحقق إذا كان الحساب يتطلب صراحة مركز تكلفة
                if acc.requires_cost_center:
                    # القيد اليدوي (strict_cost_center=True): إدخال مقصود — مركز إلزامي كما كان.
                    # الترحيل الآلي (مبيعات/POS/رواتب/تسويات): مركز الشركة العام تلقائيًا
                    # بدل فشل عمليات يومية بحساب يفرض مركزًا (تدقيق 2026-11-18)
                    if strict_cost_center:
                        raise HTTPException(
                            422,
                            f"الحساب «{acc.name} ({acc.code})» يتطلب تحديد مركز تكلفة إلزاميًا",
                        )
                    default_cc = _default_cost_center_id(db, company_id)
                    if default_cc is None:
                        raise HTTPException(
                            422,
                            f"الحساب «{acc.name} ({acc.code})» يتطلب تحديد مركز تكلفة إلزاميًا — ولا يوجد مركز عام للشركة",
                        )
                    item["cost_center_id"] = default_cc
            db_item = models.JournalItem(
                entry_id=db_entry.id,
                company_id=company_id,
                account_id=item["account_id"],
                debit=item.get("debit", Decimal("0")),
                credit=item.get("credit", Decimal("0")),
                cost_center_id=item.get("cost_center_id"),
                notes=item.get("notes"),
            )
            db.add(db_item)

            if status == "pending_approval":
                continue  # الأرصدة تُطبق عند الاعتماد فقط

            delta = item.get("debit", Decimal("0")) - item.get("credit", Decimal("0"))

            if acc.type in ("liability", "equity", "revenue"):
                acc.balance -= delta
            else:
                acc.balance += delta

        # تنفيذ الموازنة: قبل الإرجاع وبعد بناء البنود — القيد الحالي مستثنى من الفعلي
        # (مُدخل بالجلسة) وإلا احتُسب مرتين. القيد pending_approval لا يُقيَّم (أثره لاحقًا).
        if status != "pending_approval":
            _enforce_budgets(db, company_id, date, items, exclude_entry_id=db_entry.id)

        db.flush()
        return db_entry

    @staticmethod
    def approve_entry(db: Session, company_id: int, entry: "models.JournalEntry", approver_id: Optional[int]) -> "models.JournalEntry":
        """اعتماد قيد معلّق: تطبيق أثره على أرصدة الحسابات ثم ترحيله."""
        if entry.status != "pending_approval":
            raise HTTPException(status.HTTP_409_CONFLICT, "القيد ليس في حالة انتظار اعتماد")
        ensure_fiscal_open(db, company_id, entry.date)
        # الموازنة تُفحص عند الاعتماد أيضًا — القيد المعلق لم يُفحص عند الإنشاء
        _enforce_budgets(
            db, company_id, entry.date,
            [{"account_id": ji.account_id, "debit": ji.debit, "credit": ji.credit} for ji in entry.items],
        )  # القيد لا يزال pending → لا يظهر في الفعلي، بلا عد مزدوج
        for ji in entry.items:
            acc = postable_account(db, company_id, ji.account_id)
            delta = (ji.debit or Decimal("0")) - (ji.credit or Decimal("0"))
            if acc.type in ("liability", "equity", "revenue"):
                acc.balance -= delta
            else:
                acc.balance += delta
        entry.status = "posted"  # type: ignore
        entry.approved_by = approver_id  # type: ignore
        entry.approved_at = datetime.now()  # type: ignore
        db.flush()
        return entry

    @staticmethod
    def roll_up_balances(db: Session, company_id: int) -> int:
        """
        Recursively updates the balances of group accounts based on their children.
        Exposed via POST /chart-of-accounts/roll-up (manager) — leaves stay authoritative
        (they are maintained by create_entry); only group headers are recomputed.
        Returns the number of group accounts updated.
        """
        accounts = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id).all()

        children_map = {}
        for acc in accounts:
            if acc.parent_id:
                children_map.setdefault(acc.parent_id, []).append(acc)

        changed = 0

        def calculate_balance(acc) -> Decimal:
            nonlocal changed
            children = children_map.get(acc.id, [])
            if not children:
                return Decimal(str(acc.balance or 0))
            total = Decimal("0")
            for child in children:
                total += calculate_balance(child)
            if Decimal(str(acc.balance or 0)) != total:
                acc.balance = total
                changed += 1
            return total

        for root in (a for a in accounts if a.parent_id is None):
            calculate_balance(root)

        return changed


def seed_default_coa(db, company_id: int) -> int:
    """Create a standard Chart of Accounts for a company if it has none.

    Returns the number of accounts created (0 if already seeded).
    Idempotent: does nothing when the company already has any ChartAccount.
    """
    spec = [
        # --- Assets ---
        ("1000", "الأصول", "asset", None, True),
        ("1100", "الأصول المتداولة", "asset", "1000", True),
        ("1110", "النقد والبنوك", "asset", "1100", True),
        ("1111", "الصندوق (Cash)", "asset", "1110", False),
        ("1112", "حساب بنكي (Bank)", "asset", "1110", False),
        ("1115", "حافظة الشيكات (Cheques Under Collection)", "asset", "1110", False),
        ("1130", "إنتاج تحت التشغيل (WIP)", "asset", "1100", False),
        ("1120", "ذمم العملاء (Accounts Receivable)", "asset", "1100", False),
        ("1101", "المخزون (Inventory)", "asset", "1100", False),
        ("1103", "مخزون تحت النقل (In-Transit)", "asset", "1100", False),
        ("1140", "مصروفات مدفوعة مقدماً (Prepaid)", "asset", "1100", False),
        ("1200", "الأصول الثابتة", "asset", "1000", True),
        ("1210", "المعدات (Equipment)", "asset", "1200", False),
        ("1220", "المركبات (Vehicles)", "asset", "1200", False),
        ("1230", "الأثاث والتجهيزات", "asset", "1200", False),
        ("1290", "الاستهلاك المتراكم (Accumulated Depreciation)", "asset", "1200", False),
        # --- Liabilities ---
        ("2000", "الخصوم", "liability", None, True),
        ("2100", "الخصوم المتداولة", "liability", "2000", True),
        ("2110", "ذمم الموردين (Accounts Payable)", "liability", "2100", False),
        ("2111", "شيكات مصروفة (Issued Cheques)", "liability", "2100", False),
        ("2120", "مصاريف مستحقة (Accrued Expenses)", "liability", "2100", False),
        ("2130", "ضريبة القيمة المضافة (VAT Payable)", "liability", "2100", False),
        ("1145", "ضريبة القيمة المضافة على المشتريات (VAT Input)", "asset", "1100", False),
        ("2140", "رواتب مستحقة (Salaries Payable)", "liability", "2100", False),
        ("2135", "ضريبة الخصم والإضافة المستحقة (Withholding Tax Payable)", "liability", "2100", False),
        ("2200", "الخصوم طويلة الأجل", "liability", "2000", True),
        ("2210", "قروض (Loans Payable)", "liability", "2200", False),
        # --- Equity ---
        ("3000", "حقوق الملكية", "equity", None, True),
        ("3100", "رأس المال (Capital)", "equity", "3000", False),
        ("3200", "الأرباح المبقاة (Retained Earnings)", "equity", "3000", False),
        ("3900", "أرصدة افتتاحية (Opening Balances)", "equity", "3000", False),
        # --- Revenue ---
        ("4000", "الإيرادات", "revenue", None, True),
        ("4100", "إيرادات المبيعات", "revenue", "4000", True),
        ("4101", "إيرادات المبيعات (Sales Revenue)", "revenue", "4100", False),
        ("4200", "إيرادات أخرى", "revenue", "4000", False),
        # --- Expenses ---
        ("5000", "المصاريف", "expense", None, True),
        ("5100", "تكلفة البضاعة المباعة (COGS)", "expense", "5000", False),
        ("5200", "المصاريف التشغيلية", "expense", "5000", True),
        ("5210", "الرواتب والأجور", "expense", "5200", False),
        ("5220", "الإيجار", "expense", "5200", False),
        ("5230", "الخدمات (كهرباء/ماء/انترنت)", "expense", "5200", False),
        ("5240", "الاستهلاك (Depreciation)", "expense", "5200", False),
        ("5250", "التسويق والإعلان", "expense", "5200", False),
        ("5260", "لوازم مكتبية", "expense", "5200", False),
        ("5300", "المصاريف المالية", "expense", "5000", True),
        ("5310", "رسوم بنكية", "expense", "5300", False),
        # --- Additional assets ---
        ("1150", "استثمارات قصيرة الأجل", "asset", "1100", False),
        ("1240", "الأصول غير الملموسة", "asset", "1200", True),
        ("1241", "برمجيات (Software)", "asset", "1240", False),
        ("1242", "براءات/علامات تجارية", "asset", "1240", False),
        ("1291", "الاستهلاك المتراكم (غير ملموس)", "asset", "1240", False),
        # --- Additional liabilities ---
        ("2150", "دفعات مقدمة من العملاء", "liability", "2100", False),
        ("2160", "قروض قصيرة الأجل/ découvert", "liability", "2100", False),
        ("2170", "فوائد مستحقة", "liability", "2100", False),
        ("2220", "الضرائب المؤجلة", "liability", "2200", False),
        # --- Additional equity ---
        ("3300", "سحوبات المالك (Drawings)", "equity", "3000", False),
        # --- Additional revenue ---
        ("4102", "مرتجعات المبيعات (contra)", "revenue", "4100", False),
        ("4210", "إيرادات خدمات", "revenue", "4200", False),
        ("4220", "إيرادات فوائد", "revenue", "4200", False),
        ("4230", "إيرادات أخرى", "revenue", "4200", False),
        # --- Additional expenses ---
        ("5110", "شحن/نقل (Inbound Freight)", "expense", "5100", False),
        ("5270", "التأمين", "expense", "5200", False),
        ("5280", "رسوم مهنية (قانونية/محاسبية)", "expense", "5200", False),
        ("5290", "سفر وضيافة", "expense", "5200", False),
        ("5295", "فروقات الجرد والمخزون (Inventory Variance)", "expense", "5200", False),
        ("5320", "صيانة وإصلاح", "expense", "5200", False),
        ("5330", "رسوم جمركية", "expense", "5200", False),
        ("5340", "ديون معدومة (Bad Debt)", "expense", "5200", False),
        ("5400", "مصاريف فوائد", "expense", "5300", False),
        ("5500", "ضريبة الدخل", "expense", "5000", False),
        ("5600", "مصاريف متنوعة", "expense", "5000", False),
        # --- Niche/specialized accounts ---
        ("1113", "نقد معادل (Money Market)", "asset", "1110", False),
        ("1114", "نقد مقيد (Restricted Cash)", "asset", "1110", False),
        ("2180", "إيرادات مؤجلة (Deferred Revenue)", "liability", "2100", False),
        ("2190", "مخصص ضمان (Warranty Provision)", "liability", "2100", False),
        ("2191", "مخصص مزايا موظفين (Pension/Gratuity)", "liability", "2100", False),
        ("3500", "فائض إعادة تقييم (Revaluation Surplus)", "equity", "3000", False),
        ("4240", "أرباح صرف (FX Gains)", "revenue", "4200", False),
        ("5350", "خسائر صرف (FX Losses)", "expense", "5300", False),
    ]
    existing_codes = {c[0] for c in db.query(models.ChartAccount.code).filter(models.ChartAccount.company_id == company_id).all()}
    if not any(code not in existing_codes for code, *_ in spec):
        return 0  # every default account already exists (companies may also have custom accounts)

    # (code, name, type, parent_code, is_group)


    by_code = {}
    created = 0
    for code, name, typ, parent_code, is_group in spec:
        if code in existing_codes:
            # reuse existing account for parent linking
            ex = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == code).first()
            if ex is not None:
                by_code[code] = ex
            continue
        parent_id = by_code[parent_code].id if parent_code and parent_code in by_code else None
        # if parent not yet created (existing), look it up
        if parent_id is None and parent_code is not None:
            pacc = db.query(models.ChartAccount).filter(models.ChartAccount.company_id == company_id, models.ChartAccount.code == parent_code).first()
            if pacc is not None:
                parent_id = pacc.id
        acc = models.ChartAccount(
            company_id=company_id,
            code=code,
            name=name,
            type=typ,
            parent_id=parent_id,
            is_group=is_group,
            balance=0,
            is_active=True,
        )
        db.add(acc)
        db.flush()
        by_code[code] = acc
        created += 1

    # بلا commit هنا — البذرة جزء من معاملة المستدعي (قاعدة الذرية: endpoint واحد commit واحد)
    return created
