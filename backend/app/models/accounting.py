"""Accounting models: chart of accounts, cost centers, fiscal periods, journals, budgets, recurring journals and fixed assets."""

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


class ChartAccount(TenantOwned, Base):
    """The Chart of Accounts (CoA).
    Hierarchical structure: parent_id allows grouping.
    is_group = True means it's a category/group and cannot have transactions.
    """
    __tablename__ = "chart_accounts"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_coa_company_code"),
    )

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    code = Column(String(50), nullable=False, index=True)
    parent_id = Column(Integer, ForeignKey("chart_accounts.id", ondelete="CASCADE"), nullable=True, index=True)
    type = Column(String(20), nullable=False)  # asset | liability | equity | revenue | expense
    is_group = Column(Boolean, nullable=False, default=False, server_default="false")
    requires_cost_center = Column(Boolean, nullable=False, default=False, server_default="false")
    balance = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    parent = relationship("ChartAccount", backref="children", remote_side=[id])


class CostCenter(TenantOwned, Base):
    __tablename__ = "cost_centers"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_cc_company_code"),)

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    code = Column(String(50), nullable=False, index=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class FiscalYear(TenantOwned, Base):
    __tablename__ = "fiscal_years"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(50), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    is_closed = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    periods = relationship("FiscalPeriod", back_populates="fiscal_year", cascade="all, delete-orphan")


class FiscalPeriod(TenantOwned, Base):
    """شهر مالي داخل السنة — إقفال شهري مستقل (المحاسب المصري يقفل شهريًا عادة)."""
    __tablename__ = "fiscal_periods"
    __table_args__ = (UniqueConstraint("company_id", "fiscal_year_id", "start_date", name="uq_fiscal_period_start"),)

    id = Column(Integer, primary_key=True, index=True)
    fiscal_year_id = Column(Integer, ForeignKey("fiscal_years.id"), nullable=False, index=True)
    name = Column(String(30), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    is_closed = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    fiscal_year = relationship("FiscalYear", back_populates="periods")


class RecurringJournal(TenantOwned, Base):
    """قالب قيد متكرر (إيجار/رواتب): يُرحّل عند استحقاقه عبر POST /run."""
    __tablename__ = "recurring_journals"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    description = Column(Text, nullable=False)
    reference = Column(String(100), nullable=True)
    frequency = Column(String(20), nullable=False, default="monthly", server_default="monthly")
    day_of_month = Column(Integer, nullable=False, default=1, server_default="1")
    next_run_date = Column(Date, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    items = Column(JSON, nullable=False, default=list)  # [{account_id, debit, credit, cost_center_id, notes}]
    last_run_entry_id = Column(Integer, ForeignKey("journal_entries.id", ondelete="SET NULL"), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class FixedAsset(TenantOwned, Base):
    __tablename__ = "fixed_assets"

    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_fa_company_code"),)

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    code = Column(String(50), nullable=False, index=True)
    asset_type = Column(String(100), nullable=False)
    purchase_date = Column(Date, nullable=False)
    cost = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    accumulated_depreciation = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    current_book_value = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    depreciation_method = Column(String(50), nullable=False)
    useful_life_years = Column(Integer, nullable=False)
    salvage_value = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class JournalEntry(TenantOwned, Base):
    __tablename__ = "journal_entries"
    # أهم عمود استعلام محاسبي (ميزان مراجعة/أقفال فترات) — تدقيق 2026-11-18
    __table_args__ = (
        Index("ix_journal_entries_company_date", "company_id", "date"),
    )

    id = Column(Integer, primary_key=True, index=True)
    date = Column(Date, nullable=False, server_default=func.current_date())
    description = Column(Text, nullable=False)
    reference = Column(String(100), nullable=True)
    status = Column(String(20), nullable=False, default="posted", server_default="posted", index=True)  # posted | pending_approval | rejected
    approved_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    items = relationship("JournalItem", back_populates="entry", cascade="all, delete-orphan")


class JournalItem(TenantOwned, Base):
    __tablename__ = "journal_items"
    # حماية الدفاتر على مستوى القاعدة: بند القيد طرف واحد غير سالب —
    # (توازن القيد الكامل يُحرس بمشغّل Postgres في ترحيلة acc2026111401)
    __table_args__ = (
        CheckConstraint("debit >= 0 AND credit >= 0 AND (debit = 0 OR credit = 0)", name="ck_journal_item_sides"),
    )

    id = Column(Integer, primary_key=True, index=True)
    entry_id = Column(Integer, ForeignKey("journal_entries.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id = Column(Integer, ForeignKey("chart_accounts.id", ondelete="RESTRICT"), nullable=False, index=True)
    cost_center_id = Column(Integer, ForeignKey("cost_centers.id"), nullable=True, index=True)
    debit = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    credit = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    notes = Column(Text, nullable=True)

    entry = relationship("JournalEntry", back_populates="items")
    account = relationship("ChartAccount")
    cost_center = relationship("CostCenter")


class Budget(TenantOwned, Base):
    """موازنة سنوية لشركة: بنود مخططة لكل (حساب إيراد/مصروف، شهر).

    تُقارن بالفعلي المحسوب من القيود المُرحّلة في تقرير الموازنة — موازنة واحدة لكل سنة."""

    __tablename__ = "budgets"
    __table_args__ = (UniqueConstraint("company_id", "year", name="uq_budget_company_year"),)

    id = Column(Integer, primary_key=True, index=True)
    year = Column(Integer, nullable=False, index=True)
    name = Column(String(150), nullable=False)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BudgetLine(TenantOwned, Base):
    """بند موازنة: المبلغ المخطط لحساب (إيراد أو مصروف) في شهر محدد من سنة الموازنة."""

    __tablename__ = "budget_lines"
    __table_args__ = (
        UniqueConstraint("company_id", "budget_id", "account_id", "month", name="uq_budget_line_company_budget_account_month"),
        CheckConstraint("month BETWEEN 1 AND 12", name="ck_budget_line_month"),
    )

    id = Column(Integer, primary_key=True, index=True)
    budget_id = Column(Integer, ForeignKey("budgets.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id = Column(Integer, ForeignKey("chart_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    month = Column(Integer, nullable=False)
    amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
