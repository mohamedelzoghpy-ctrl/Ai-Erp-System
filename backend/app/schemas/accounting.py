"""Accounting schemas: party statements and aging, cash flow, reconciliation, chart of accounts, cost centers, fiscal years/periods, journal entries, fixed assets, general ledger, recurring journals."""

from datetime import date, date as _date, datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from .common import Day, ORMModel

class ReconcileLine(BaseModel):
    account_id: int
    code: str
    name: str
    type: str
    stored: Decimal
    ledger: Decimal
    drift: Decimal


class ReconcileOut(BaseModel):
    lines: List[ReconcileLine]
    total_stored: Decimal
    total_ledger: Decimal
    total_drift: Decimal
    changed: int = 0
    journal_entry_id: Optional[int] = None
    cash_synced: int = 0


class ReconcileApplyIn(BaseModel):
    """تسوية مختارة: إعادة بناء الرصيد المخزن من الدفتر أو ترحيل الفرق كقيد موزون."""
    account_ids: Optional[List[int]] = None  # None = كل الحسابات المتنافرة
    mode: Literal["rebuild", "journal"] = "rebuild"
    counter_account_id: Optional[int] = None  # إلزامي في وضع journal


class StatementLine(BaseModel):
    date: Day
    type: Literal["sale", "purchase", "receipt", "payment", "sale_return", "purchase_return"]
    ref: str
    description: str
    charge: Decimal  # increases the balance (sale to a customer / purchase from a supplier)
    payment: Decimal  # decreases the balance (money received / paid)
    balance: Decimal  # running balance after this line


class Statement(BaseModel):
    kind: Literal["customer", "supplier"]
    party_id: int
    party_name: str
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    opening: Decimal
    lines: List[StatementLine]
    total_charges: Decimal
    total_payments: Decimal
    closing: Decimal


class BalanceRow(BaseModel):
    party_id: int
    name: str
    phone: Optional[str] = None
    balance: Decimal


class BalancesReport(BaseModel):
    total: Decimal
    rows: List[BalanceRow]


class AgingRow(BaseModel):
    party_id: int
    name: str
    phone: Optional[str] = None
    opening: Decimal  # unpaid part of the opening balance
    current: Decimal  # 0-30 days
    d31_60: Decimal
    d61_90: Decimal
    d90_plus: Decimal
    total: Decimal


class AgingReport(BaseModel):
    as_of: date
    total_opening: Decimal
    total_current: Decimal
    total_d31_60: Decimal
    total_d61_90: Decimal
    total_d90_plus: Decimal
    total_total: Decimal
    rows: List[AgingRow]


class CashFlowRow(BaseModel):
    """سطر في قائمة التدفقات النقدية: الحساب المقابل وأثره على النقدية."""
    code: str
    name: str
    amount: Decimal


class CashFlowStatement(BaseModel):
    """قائمة التدفقات النقدية — الطريقة المباشرة من حركة حسابات النقدية."""
    date_from: date
    date_to: date
    opening: Decimal
    closing: Decimal
    net_change: Decimal
    operating: List[CashFlowRow]
    operating_total: Decimal
    investing: List[CashFlowRow]
    investing_total: Decimal
    financing: List[CashFlowRow]
    financing_total: Decimal


class ChartAccountBase(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    code: str = Field(min_length=1, max_length=50)
    type: Literal["asset", "liability", "equity", "revenue", "expense"]
    is_group: bool = False
    requires_cost_center: bool = False
    is_active: bool = True


class ChartAccountCreate(ChartAccountBase):
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    parent_id: Optional[int] = None


class ChartAccountUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    type: Optional[Literal["asset", "liability", "equity", "revenue", "expense"]] = None
    is_group: Optional[bool] = None
    requires_cost_center: Optional[bool] = None
    parent_id: Optional[int] = None
    is_active: Optional[bool] = None


class ChartAccountOut(ChartAccountBase, ORMModel):
    id: int
    parent_id: Optional[int] = None
    balance: Decimal
    created_at: datetime


class CostCenterBase(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    code: str = Field(min_length=1, max_length=50)
    is_active: bool = True


class CostCenterCreate(CostCenterBase):
    pass


class CostCenterUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    is_active: Optional[bool] = None


class CostCenterOut(CostCenterBase, ORMModel):
    id: int
    created_at: datetime


class FiscalYearBase(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    start_date: date
    end_date: date
    is_closed: bool = False


class FiscalYearCreate(FiscalYearBase):
    pass


class FiscalYearUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=50)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    is_closed: Optional[bool] = None


class FiscalYearOut(FiscalYearBase, ORMModel):
    id: int
    created_at: datetime


class JournalItemBase(BaseModel):
    account_id: int
    debit: Decimal = Field(default=Decimal("0"), ge=0)
    credit: Decimal = Field(default=Decimal("0"), ge=0)
    cost_center_id: Optional[int] = None
    notes: Optional[str] = None


class JournalItemCreate(JournalItemBase):
    pass


class JournalItemOut(JournalItemBase, ORMModel):
    id: int
    account_name: Optional[str] = None


class JournalEntryBase(BaseModel):
    # NOTE: annotated with the `_date` alias — under pydantic 2.14 a field named `date`
    # with `Optional[date]` resolves the annotation against the class namespace, where
    # the default (None) shadows the datetime import, silently making it None-only.
    date: Optional[_date] = None
    description: str = Field(min_length=1)
    reference: Optional[str] = None


class JournalEntryCreate(JournalEntryBase):
    items: List[JournalItemCreate] = Field(min_length=2)

    @model_validator(mode="after")
    def _check_balance(self):
        total_debit = sum(item.debit for item in self.items)
        total_credit = sum(item.credit for item in self.items)
        if total_debit != total_credit:
            raise ValueError(f"Journal entry must balance. Debit ({total_debit}) != Credit ({total_credit})")
        return self


class JournalEntryUpdate(BaseModel):
    date: Optional[_date] = None  # `_date` alias: see JournalEntryBase note
    description: Optional[str] = Field(default=None, min_length=1)
    reference: Optional[str] = None


class JournalEntryOut(JournalEntryBase, ORMModel):
    id: int
    company_id: int
    status: str = "posted"
    approved_by: Optional[int] = None
    approved_at: Optional[datetime] = None
    created_by: Optional[int] = None
    created_at: datetime
    items: List[JournalItemOut]


class FixedAssetBase(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    code: str = Field(min_length=1, max_length=50)
    asset_type: str = Field(min_length=1, max_length=50)
    purchase_date: date
    cost: Decimal = Field(ge=0)
    accumulated_depreciation: Decimal = Field(default=Decimal("0"), ge=0)
    current_book_value: Decimal = Field(ge=0)
    depreciation_method: str = Field(min_length=1, max_length=50)
    useful_life_years: int = Field(ge=0)
    salvage_value: Decimal = Field(default=Decimal("0"), ge=0)
    is_active: bool = True


class FixedAssetCreate(FixedAssetBase):
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)


class FixedAssetUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    asset_type: Optional[str] = Field(default=None, min_length=1, max_length=50)
    purchase_date: Optional[date] = None
    cost: Optional[Decimal] = Field(default=None, ge=0)
    accumulated_depreciation: Optional[Decimal] = Field(default=None, ge=0)
    current_book_value: Optional[Decimal] = Field(default=None, ge=0)
    depreciation_method: Optional[str] = Field(default=None, min_length=1, max_length=50)
    useful_life_years: Optional[int] = Field(default=None, ge=0)
    salvage_value: Optional[Decimal] = Field(default=None, ge=0)
    is_active: Optional[bool] = None


class FixedAssetOut(FixedAssetBase, ORMModel):
    id: int
    company_id: int
    created_at: datetime


class FixedAssetDepreciateIn(BaseModel):
    amount: Decimal = Field(gt=0)
    date: Optional[date] = None


class FixedAssetDisposeIn(BaseModel):
    disposal_proceeds: Decimal = Field(default=Decimal("0"), ge=0)
    safe_id: Optional[int] = None
    bank_id: Optional[int] = None
    date: Optional[date] = None


class LedgerEntryOut(BaseModel):
    date: date
    description: str
    reference: Optional[str] = None
    account_code: str
    account_name: str
    account_type: str
    debit: Decimal
    credit: Decimal
    cost_center: Optional[str] = None
    notes: Optional[str] = None

    @classmethod
    def from_journal_item(cls, je, ji) -> "LedgerEntryOut":
        account = ji.account
        cc = ji.cost_center
        return cls(
            date=je.date,
            description=je.description,
            reference=je.reference,
            account_code=account.code,
            account_name=account.name,
            account_type=account.type,
            debit=ji.debit,
            credit=ji.credit,
            cost_center=cc.code if cc else None,
            notes=ji.notes,
        )


class FiscalPeriodOut(ORMModel):
    id: int
    fiscal_year_id: int
    name: str
    start_date: date
    end_date: date
    is_closed: bool


class RecurringJournalItemIn(BaseModel):
    account_id: int
    debit: Decimal = Field(default=Decimal("0"), ge=0)
    credit: Decimal = Field(default=Decimal("0"), ge=0)
    cost_center_id: Optional[int] = None
    notes: Optional[str] = None


class RecurringJournalCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    description: str = Field(min_length=1)
    reference: Optional[str] = Field(default=None, max_length=100)
    day_of_month: int = Field(default=1, ge=1, le=28)
    next_run_date: date
    is_active: bool = True
    items: List[RecurringJournalItemIn] = Field(min_length=2)


class RecurringJournalUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    description: Optional[str] = None
    reference: Optional[str] = Field(default=None, max_length=100)
    day_of_month: Optional[int] = Field(default=None, ge=1, le=28)
    next_run_date: Optional[date] = None
    is_active: Optional[bool] = None
    items: Optional[List[RecurringJournalItemIn]] = None


class RecurringJournalOut(ORMModel):
    id: int
    company_id: int
    name: str
    description: str
    reference: Optional[str] = None
    frequency: str
    day_of_month: int
    next_run_date: date
    is_active: bool
    items: list
    last_run_entry_id: Optional[int] = None
    created_at: datetime
