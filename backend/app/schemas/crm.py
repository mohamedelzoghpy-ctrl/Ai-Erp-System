"""CRM schemas: leads, activities, bulk operations, lead quotations, funnel analytics."""

from datetime import datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from .common import ORMModel

class LeadQuotationItemIn(BaseModel):
    product_id: int
    quantity: float = Field(gt=0)
    unit_price: Decimal = Field(ge=0)


class LeadQuotationIn(BaseModel):
    warehouse_id: int
    items: List[LeadQuotationItemIn] = Field(min_length=1)
    notes: Optional[str] = Field(default=None, max_length=300)


class CrmRepPerformanceRow(BaseModel):
    rep_id: Optional[int] = None
    rep_name: Optional[str] = None
    open_leads: int
    open_pipeline_value: Decimal
    won_count: int
    won_value: Decimal
    lost_count: int
    win_rate_pct: Optional[float] = None


class CrmStaleLeadRow(BaseModel):
    id: int
    code: str
    name: str
    company_name: Optional[str] = None
    phone: Optional[str] = None
    status: str
    expected_value: Decimal
    assigned_rep_id: Optional[int] = None
    rep_name: Optional[str] = None
    last_activity_at: datetime
    stale_days: int


class DuplicateMatchOut(BaseModel):
    kind: str                      # lead | customer
    id: int
    name: str
    phone: Optional[str] = None
    code: str


class DuplicateCheckOut(BaseModel):
    phone: str
    duplicates: List[DuplicateMatchOut] = []


class FunnelStageRow(BaseModel):
    stage: str
    count: int
    expected_value: Decimal


class CrmFunnelOut(BaseModel):
    stages: List[FunnelStageRow] = []
    open_pipeline_value: Decimal
    won_count: int
    won_value: Decimal
    lost_count: int
    win_rate_pct: Optional[float] = None          # الفائز / (الفائز + المفقود)
    avg_won_value: Optional[Decimal] = None
    avg_days_to_win: Optional[float] = None


class CrmSourceRow(BaseModel):
    source: str
    count: int
    won_count: int
    lost_count: int
    open_count: int
    won_value: Decimal
    win_rate_pct: Optional[float] = None


LeadSource = Literal["walk_in", "phone", "social", "referral", "exhibition", "other"]


LeadStatus = Literal["new", "contacted", "qualified", "won", "lost"]


class CrmBulkIn(BaseModel):
    ids: List[int] = Field(min_length=1, max_length=500)
    action: Literal["assign_rep", "set_stage", "set_follow_up"]
    assigned_rep_id: Optional[int] = None
    status: Optional[LeadStatus] = None
    lost_reason: Optional[str] = Field(default=None, max_length=200)
    next_follow_up_at: Optional[datetime] = None


class CrmBulkOut(BaseModel):
    updated: int
    skipped: List[dict] = []


ActivityKind = Literal["note", "call", "meeting", "system", "task"]


class CrmLeadBase(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    company_name: Optional[str] = Field(default=None, max_length=150)
    phone: Optional[str] = Field(default=None, max_length=50)
    email: Optional[str] = Field(default=None, max_length=150)
    address: Optional[str] = None
    source: LeadSource = "walk_in"
    status: LeadStatus = "new"
    expected_value: Decimal = Field(default=Decimal("0"), ge=0)
    assigned_rep_id: Optional[int] = None
    next_follow_up_at: Optional[datetime] = None   # موعد المتابعة القادم
    notes: Optional[str] = None


class CrmLeadCreate(CrmLeadBase):
    code: Optional[str] = Field(default=None, max_length=50)


class CrmLeadUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    company_name: Optional[str] = Field(default=None, max_length=150)
    phone: Optional[str] = Field(default=None, max_length=50)
    email: Optional[str] = Field(default=None, max_length=150)
    address: Optional[str] = None
    source: Optional[LeadSource] = None
    status: Optional[LeadStatus] = None
    expected_value: Optional[Decimal] = Field(default=None, ge=0)
    assigned_rep_id: Optional[int] = None
    next_follow_up_at: Optional[datetime] = None
    lost_reason: Optional[str] = Field(default=None, max_length=200)
    notes: Optional[str] = None


class CrmLeadOut(CrmLeadBase, ORMModel):
    id: int
    code: str
    lost_reason: Optional[str] = None
    converted_customer_id: Optional[int] = None
    created_at: datetime
    updated_at: datetime


class CrmActivityCreate(BaseModel):
    kind: ActivityKind = "note"
    body: str = Field(min_length=1)
    due_at: Optional[datetime] = None   # للمهام: تاريخ الاستحقاق


class CrmTaskOut(ORMModel):
    id: int
    lead_id: int
    lead_name: Optional[str] = None
    lead_code: Optional[str] = None
    body: str
    due_at: Optional[datetime] = None
    done_at: Optional[datetime] = None
    created_at: datetime


class CrmActivityOut(ORMModel):
    id: int
    lead_id: int
    kind: ActivityKind
    body: str
    created_by: Optional[int] = None
    created_at: datetime
    due_at: Optional[datetime] = None
    done_at: Optional[datetime] = None
