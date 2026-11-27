"""Payment models: vouchers, categories, withholding and tax settings, cheques, safes, banks, bank statements and rep commission runs."""

from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import relationship

from ..database import Base
from .common import TenantOwned


class Safe(TenantOwned, Base):
    __tablename__ = "safes"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_safe_company_code"),)

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    code = Column(String(50), nullable=False, index=True)
    branch_id = Column(Integer, ForeignKey("branches.id", ondelete="RESTRICT"), nullable=False, index=True)
    # Linked account in the CoA
    chart_account_id = Column(Integer, ForeignKey("chart_accounts.id"), nullable=True, index=True)
    balance = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    branch = relationship("Branch")
    chart_account = relationship("ChartAccount")


class Bank(TenantOwned, Base):
    __tablename__ = "banks"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_bank_company_code"),)

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    code = Column(String(50), nullable=False, index=True)
    account_number = Column(String(60), nullable=True)
    branch_id = Column(Integer, ForeignKey("branches.id", ondelete="RESTRICT"), nullable=True, index=True)  # NULL = الشركة ككل
    # Linked account in the CoA
    chart_account_id = Column(Integer, ForeignKey("chart_accounts.id"), nullable=True, index=True)
    balance = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    chart_account = relationship("ChartAccount")
    branch = relationship("Branch")

    @property
    def branch_name(self) -> str | None:
        return self.branch.name if self.branch else None


class Payment(TenantOwned, Base):
    """Money received (receipt) or paid out (payment).

    A voucher has at most one party: a customer (receipt), a supplier (payment), or no party at
    all for general income / general expense vouchers (then category_id is set and a safe or
    bank must hold the money). Payments are never edited or deleted: a mistake is corrected by
    voiding the payment (status 'voided'), which removes it from balances.
    """

    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("NOT (customer_id IS NOT NULL AND supplier_id IS NOT NULL)", name="ck_payment_party_shape"),
        CheckConstraint("amount > 0", name="ck_payment_amount_positive"),
        Index("ix_payments_company_paid_on", "company_id", "paid_on"),
    )

    id = Column(Integer, primary_key=True, index=True)
    kind = Column(String(10), nullable=False, default="receipt", server_default="receipt", index=True)  # receipt | payment
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=True, index=True)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=True, index=True)
    safe_id = Column(Integer, ForeignKey("safes.id"), nullable=True, index=True)
    bank_id = Column(Integer, ForeignKey("banks.id"), nullable=True, index=True)
    category_id = Column(Integer, ForeignKey("payment_categories.id", ondelete="SET NULL"), nullable=True)
    amount = Column(Numeric(14, 2), nullable=False)
    method = Column(String(20), nullable=False, default="cash", server_default="cash")  # cash | bank | wallet | cheque
    reference = Column(String(100), nullable=True)
    notes = Column(Text, nullable=True)
    paid_on = Column(Date, nullable=False, server_default=func.current_date())
    # سند بعملة أجنبية: amount يبقى بالجنيه — العملة والمبلغ الأجنبي وسعر الصرف إثبات
    # عملة السند
    currency_id = Column(Integer, ForeignKey("currencies.id", ondelete="SET NULL"), nullable=True)
    exchange_rate = Column(Numeric(14, 6), nullable=True)
    foreign_amount = Column(Numeric(14, 2), nullable=True)
    # ضريبة الخصم والإضافة: جزء من السند محتجز توريدًا للمصلحة — النقدية الفعلية = amount − withholding_amount
    withholding_amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    withholding_code_id = Column(Integer, ForeignKey("withholding_codes.id", ondelete="SET NULL"), nullable=True)
    status = Column(String(10), nullable=False, default="posted", server_default="posted", index=True)  # posted | voided
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    voided_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    voided_at = Column(DateTime(timezone=True), nullable=True)

    customer = relationship("Customer")
    supplier = relationship("Supplier")
    safe = relationship("Safe")
    bank = relationship("Bank")
    company = relationship("Company")
    category = relationship("PaymentCategory")
    withholding_code = relationship("WithholdingCode")

    @property
    def category_name(self) -> str | None:
        return self.category.name if self.category else None


class WithholdingCode(TenantOwned, Base):
    """أكواد ضريبة الخصم والإضافة (المادة 62 من قانون 91/2005): نوع التوريد ونسبته.

    تُبذر أنواع افتراضية (سلع 1% · خدمات 3% · مهن حرة 5% ...) وتُعدَّل بحرية لكل شركة.
    """

    __tablename__ = "withholding_codes"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_withholding_code_name"),)

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    rate = Column(Numeric(5, 2), nullable=False)  # نسبة مئوية على قيمة الفاتورة قبل VAT
    is_active = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class TaxSetting(TenantOwned, Base):
    """إعدادات ضريبية لكل شركة — kind='payroll' لضريبة كسب العمل (قابلة للتعديل)."""

    __tablename__ = "tax_settings"
    __table_args__ = (UniqueConstraint("company_id", "kind", name="uq_tax_setting_kind"),)

    id = Column(Integer, primary_key=True, index=True)
    kind = Column(String(20), nullable=False, default="payroll", server_default="payroll", index=True)
    personal_exemption = Column(Numeric(14, 2), nullable=False, default=20000, server_default="20000")
    wage_reduction_percent = Column(Numeric(5, 2), nullable=False, default=0, server_default="0")
    social_insurance_percent = Column(Numeric(5, 2), nullable=False, default=11, server_default="11")
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class TaxBracket(TenantOwned, Base):
    """شريحة ضريبية تصاعدية — kind='payroll': من min_amount (شامل) إلى max_amount (غير شامل، NULL = ما بعدها)."""

    __tablename__ = "tax_brackets"

    id = Column(Integer, primary_key=True, index=True)
    kind = Column(String(20), nullable=False, default="payroll", server_default="payroll", index=True)
    min_amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    max_amount = Column(Numeric(14, 2), nullable=True)  # NULL = مفتوحة حتى ما لا نهاية
    rate = Column(Numeric(5, 2), nullable=False)
    sort = Column(Integer, nullable=False, default=0, server_default="0")


class PaymentCategory(TenantOwned, Base):
    """بنود القبض والصرف: selectable labels on receipt / payment vouchers."""

    __tablename__ = "payment_categories"
    __table_args__ = (UniqueConstraint("company_id", "kind", "name", name="uq_payment_category_name"),)

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    kind = Column(String(10), nullable=False, default="receipt", server_default="receipt", index=True)  # receipt | payment
    requires_party = Column(Boolean, nullable=False, default=True, server_default=text("true"))  # force customer/supplier on the voucher
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Cheque(TenantOwned, Base):
    """حافظة الشيكات: cheques received from customers or issued to suppliers.

    Every cheque is backed by a Payment voucher (method='cheque') so party balances and
    statements stay consistent. Lifecycle:
      received: under_collection -> collected (cash/bank) | returned
      issued:   issued -> cashed (drawn from the bank) | returned
    """

    __tablename__ = "cheques"

    id = Column(Integer, primary_key=True, index=True)
    direction = Column(String(10), nullable=False, index=True)  # received | issued
    number = Column(String(60), nullable=False)
    bank_id = Column(Integer, ForeignKey("banks.id"), nullable=False, index=True)  # البنك المسحوب عليه
    amount = Column(Numeric(14, 2), nullable=False)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=True, index=True)  # received cheques
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=True, index=True)  # issued cheques
    cheque_date = Column(Date, nullable=False, server_default=func.current_date())
    due_date = Column(Date, nullable=True)
    status = Column(String(20), nullable=False, default="under_collection", server_default="under_collection", index=True)
    payment_id = Column(Integer, ForeignKey("payments.id"), nullable=True, index=True)  # the voucher that recorded it
    notes = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    bank = relationship("Bank")
    customer = relationship("Customer")
    supplier = relationship("Supplier")
    company = relationship("Company")
    payment = relationship("Payment")

    @property
    def party_name(self) -> str | None:
        party = self.customer if self.direction == "received" else self.supplier
        return party.name if party else None


class BankStatementLine(TenantOwned, Base):
    """سطر من كشف حساب بنك مستورد — يُطابق يدويًا/آليًا مع سندات القبض والصرف."""
    __tablename__ = "bank_statement_lines"
    __table_args__ = (Index("ix_bank_stmt_bank_date", "company_id", "bank_id", "value_date"),)

    id = Column(Integer, primary_key=True, index=True)
    bank_id = Column(Integer, ForeignKey("banks.id", ondelete="CASCADE"), nullable=False, index=True)
    value_date = Column(Date, nullable=False)
    description = Column(String(500), nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)  # موجب = داخل للبنك، سالب = خارج
    reference = Column(String(200), nullable=True)
    matched_payment_id = Column(Integer, ForeignKey("payments.id", ondelete="SET NULL"), nullable=True)
    # سطر مُرحَّل كقيد تسوية (فروق) — يمنع الترحيل المزدوج ويوثق أثره
    posted_in_entry_id = Column(Integer, nullable=True, index=True)
    imported_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    imported_by = Column(Integer, ForeignKey("users.id"), nullable=True)

    payment = relationship("Payment", foreign_keys=[matched_payment_id])


class RepCommissionRun(TenantOwned, Base):
    """دورة صرف عمولات المندوبين: تُحسب صافي مبيعات الفترة (بعد المرتجعات)
    وتقفل الأوردرات المدرجة — فلا تحتسب عمولتها مرتين في دورة لاحقة."""

    __tablename__ = "rep_commission_runs"

    id = Column(Integer, primary_key=True, index=True)
    period_from = Column(Date, nullable=False)
    period_to = Column(Date, nullable=False)
    total = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    status = Column(String(20), nullable=False, default="posted", server_default="posted")
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    lines = relationship("RepCommissionRunLine", back_populates="run", cascade="all, delete-orphan")


class RepCommissionRunLine(TenantOwned, Base):
    __tablename__ = "rep_commission_run_lines"

    id = Column(Integer, primary_key=True, index=True)
    run_id = Column(Integer, ForeignKey("rep_commission_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    rep_id = Column(Integer, ForeignKey("sales_reps.id", ondelete="RESTRICT"), nullable=False, index=True)
    orders_count = Column(Integer, nullable=False, default=0, server_default="0")
    gross = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    returns_total = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    net = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    percent = Column(Numeric(5, 2), nullable=False, default=0, server_default="0")
    commission = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")

    run = relationship("RepCommissionRun", back_populates="lines")
    rep = relationship("SalesRep")
