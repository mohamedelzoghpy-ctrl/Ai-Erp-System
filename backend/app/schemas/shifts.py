"""Cashier shift schemas."""

from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field

class ShiftOpen(BaseModel):
    opening_cash: Decimal = Field(default=Decimal("0"), ge=0, description="Cash already in the drawer.")


class ShiftClose(BaseModel):
    counted_cash: Decimal = Field(ge=0, description="Cash actually counted in the drawer.")
    notes: Optional[str] = None


class ShiftOut(BaseModel):
    id: int
    user_id: int
    username: str
    status: str
    opened_at: datetime
    closed_at: Optional[datetime] = None
    opening_cash: Decimal
    cash_in: Decimal = Decimal("0")  # cash receipts from customers
    cash_out: Decimal = Decimal("0")  # cash payments to suppliers
    cash_refunds_in: Decimal = Decimal("0")  # cash received back from suppliers for purchase returns
    cash_refunds_out: Decimal = Decimal("0")  # cash handed back to customers for sales returns
    other_methods_in: Decimal = Decimal("0")  # bank / wallet / cheque receipts (not in the drawer)
    expected_cash: Decimal = Decimal("0")
    counted_cash: Optional[Decimal] = None
    difference: Optional[Decimal] = None  # counted - expected; negative = shortage
    notes: Optional[str] = None
    is_stale: bool = False  # still open long after it should have been closed
