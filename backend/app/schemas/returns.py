"""Sales / purchase return schemas."""

from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, Field

from .common import ORMModel
from .payments import PaymentMethod

class ReturnItemIn(BaseModel):
    order_item_id: Optional[int] = None
    product_id: Optional[int] = None  # required when the return is not tied to an order line
    quantity: float = Field(ge=1)
    unit_price: Optional[Decimal] = Field(default=None, ge=0, description="Used for order-less returns; defaults to the product's sale/cost price")


class ReturnCreate(BaseModel):
    order_id: Optional[int] = None  # when omitted the return is standalone (pick products directly)
    customer_id: Optional[int] = None  # optional party for standalone sales returns
    supplier_id: Optional[int] = None  # optional party for standalone purchase returns
    warehouse_id: Optional[int] = None  # required for standalone returns
    rep_id: Optional[int] = None  # مندوب المبيعات (مرتجع البيع)
    items: List[ReturnItemIn] = Field(min_length=1)
    refund_amount: Decimal = Field(default=Decimal("0"), ge=0, description="Cash exchanged now; the rest changes the balance.")
    method: PaymentMethod = "cash"
    tax_rate: Optional[Decimal] = Field(default=None, ge=0, le=100, description="ضريبة القيمة المضافة للمرتجع المستقل (نسبة) — لتوازن قيد 2130")
    notes: Optional[str] = None


class PurchaseReturnLineUpdate(BaseModel):
    return_item_id: Optional[int] = None  # absent = add a line; omitted existing lines are removed
    order_item_id: Optional[int] = None  # required for a new line on an original purchase order
    product_id: Optional[int] = None  # required for a new standalone line
    quantity: float = Field(ge=1)
    unit_price: Optional[Decimal] = Field(default=None, ge=0)


class PurchaseReturnUpdate(BaseModel):
    """تعديل مرتجع شراء: إضافة/حذف البنود وتعديل الكميات والتكلفة والملاحظات."""
    items: List[PurchaseReturnLineUpdate] = Field(min_length=1)
    notes: Optional[str] = None


class SalesReturnLineQty(BaseModel):
    return_item_id: int
    quantity: float = Field(ge=1)


class SalesReturnUpdate(BaseModel):
    """تعديل مرتجع بيع: كميات بنوده وملاحظاته فقط — الأسعار من بنود الأمر الأصلي لا تُمس."""
    items: List[SalesReturnLineQty] = Field(min_length=1)
    notes: Optional[str] = None


class ReturnItemOut(ORMModel):
    id: int
    order_item_id: Optional[int] = None  # NULL for standalone returns (no original order line)
    product_id: int
    product_name: Optional[str] = None
    quantity: float
    unit_price: Decimal


class ReturnOut(ORMModel):
    id: int
    kind: str  # sales | purchase
    order_id: Optional[int] = None
    party_id: Optional[int] = None
    party_name: Optional[str] = None
    warehouse_id: int
    rep_id: Optional[int] = None
    rep_name: Optional[str] = None
    total_amount: Decimal
    tax_rate: Decimal = Decimal("0")
    tax_amount: Decimal = Decimal("0")
    discount_share: Decimal = Decimal("0")
    refund_amount: Decimal
    method: str
    notes: Optional[str] = None
    created_at: datetime
    items: List[ReturnItemOut]
