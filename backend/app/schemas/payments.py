"""Payment, cheque, safe/bank statement, withholding-tax and bank-reconciliation schemas."""

from datetime import date, datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from .common import ORMModel

PaymentMethod = Literal["cash", "bank", "wallet", "cheque", "credit"]  # credit = آجل (يُخصم من رصيد الطرف)


class PaymentCategoryOut(ORMModel):
    id: int
    name: str
    kind: Literal["receipt", "payment"] = "receipt"
    requires_party: bool = True


class PaymentCategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    kind: Literal["receipt", "payment"] = "receipt"
    requires_party: bool = True


class PaymentCreate(BaseModel):
    customer_id: Optional[int] = None  # money received from this customer
    supplier_id: Optional[int] = None  # money paid to this supplier
    safe_id: Optional[int] = None  # optional safe (cash box) to debit/credit
    bank_id: Optional[int] = None  # optional bank account to debit/credit
    category_id: Optional[int] = None  # بند القبض / الصرف (required when the voucher has no party)
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    method: PaymentMethod = "cash"
    reference: Optional[str] = Field(default=None, max_length=100)
    notes: Optional[str] = None
    paid_on: Optional[date] = None  # defaults to today
    currency_id: Optional[int] = None  # عملة السند (اختياري — الافتراضي جنيه)
    foreign_amount: Optional[Decimal] = Field(default=None, gt=0)  # المبلغ بالعملة الأجنبية
    # ضريبة الخصم والإضافة: سندات الدفع للموردين فقط — المحتجز يُورَّد للمصلحة والنقدية = amount − المحتجز
    withholding_amount: Optional[Decimal] = Field(default=None, ge=0)
    withholding_code_id: Optional[int] = None
    # مركز التكلفة: يُمرَّر لسطور قيد السند (للحسابات التي تتطلب مركزًا أو للتحليل)
    cost_center_id: Optional[int] = None

    @model_validator(mode="after")
    def _party_shape(self):
        if self.customer_id is not None and self.supplier_id is not None:
            raise ValueError("Provide only one of customer_id or supplier_id")
        if self.customer_id is None and self.supplier_id is None and self.category_id is None:
            raise ValueError("A voucher with no party requires category_id (بند القبض / الصرف)")
        return self


class PaymentOut(ORMModel):
    id: int
    kind: Literal["receipt", "payment"]
    customer_id: Optional[int] = None
    supplier_id: Optional[int] = None
    safe_id: Optional[int] = None
    bank_id: Optional[int] = None
    category_id: Optional[int] = None
    category_name: Optional[str] = None
    company_name: Optional[str] = None
    safe_branch_name: Optional[str] = None
    party_name: Optional[str] = None
    amount: Decimal
    method: str
    reference: Optional[str] = None
    notes: Optional[str] = None
    paid_on: date
    currency_id: Optional[int] = None
    currency_code: Optional[str] = None
    exchange_rate: Optional[Decimal] = None
    foreign_amount: Optional[Decimal] = None
    withholding_amount: Decimal = Decimal("0")
    withholding_code_id: Optional[int] = None
    withholding_code_name: Optional[str] = None
    status: str
    created_at: datetime


ChequeDirection = Literal["received", "issued"]


class ChequeCreate(BaseModel):
    direction: ChequeDirection
    number: str = Field(min_length=1, max_length=60)
    bank_id: int  # البنك المسحوب عليه
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    customer_id: Optional[int] = None  # required when direction == "received"
    supplier_id: Optional[int] = None  # required when direction == "issued"
    cheque_date: Optional[date] = None  # defaults to today
    due_date: Optional[date] = None
    notes: Optional[str] = None

    @model_validator(mode="after")
    def _party_matches_direction(self):
        if self.direction == "received":
            if self.customer_id is None or self.supplier_id is not None:
                raise ValueError("استلام الشيك يتطلب اختيار العميل")
        else:
            if self.supplier_id is None or self.customer_id is not None:
                raise ValueError("صرف الشيك يتطلب اختيار المورد")
        return self


class ChequeOut(ORMModel):
    id: int
    direction: ChequeDirection
    number: str
    bank_id: int
    bank_name: Optional[str] = None
    bank_branch_name: Optional[str] = None
    company_name: Optional[str] = None
    amount: Decimal
    customer_id: Optional[int] = None
    supplier_id: Optional[int] = None
    party_name: Optional[str] = None
    cheque_date: date
    due_date: Optional[date] = None
    status: str
    payment_id: Optional[int] = None
    notes: Optional[str] = None
    created_at: datetime


class ChequeCollectIn(BaseModel):
    safe_id: int


class ChequeDepositIn(BaseModel):
    bank_id: int


class AccountStatementLine(BaseModel):
    entry_id: int
    date: date
    description: Optional[str] = None
    reference: Optional[str] = None
    debit: Decimal  # داخل (للخزينة/البنك)
    credit: Decimal  # خارج
    balance: Decimal


class AccountStatementOut(BaseModel):
    account_name: str
    account_code: str
    opening: Decimal
    closing: Decimal
    total_debit: Decimal
    total_credit: Decimal
    lines: List[AccountStatementLine]


class BankStatementLineOut(ORMModel):
    id: int
    bank_id: int
    value_date: date
    description: str
    amount: Decimal
    reference: Optional[str] = None
    matched_payment_id: Optional[int] = None
    posted_in_entry_id: Optional[int] = None
    matched_payment_reference: Optional[str] = None


class BankStatementMatchIn(BaseModel):
    payment_id: Optional[int] = None  # None = unmatch


class BankReconciliationSummary(BaseModel):
    bank_id: int
    statement_balance: Decimal      # صافي الكشف المستورد
    ledger_balance: Decimal         # رصيد حساب البنك في الدفاتر
    matched_total: Decimal          # صافي السطور المطابقة
    unmatched_count: int
    difference: Decimal             # الكشف − الدفاتر


class WithholdingCodeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    rate: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)
    is_active: Optional[bool] = None


class WithholdingCodeUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    rate: Optional[Decimal] = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    is_active: Optional[bool] = None


class WithholdingCodeOut(ORMModel):
    id: int
    name: str
    rate: Decimal
    is_active: bool


class TaxBracketIn(BaseModel):
    min_amount: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    max_amount: Optional[Decimal] = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    rate: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)
    sort: int = 0


class PayrollTaxSettingsUpdate(BaseModel):
    personal_exemption: Optional[Decimal] = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    wage_reduction_percent: Optional[Decimal] = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    social_insurance_percent: Optional[Decimal] = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    brackets: Optional[List[TaxBracketIn]] = None
