"""Purchase-order schemas (drafts, partial receiving)."""

from datetime import datetime
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from .common import ORMModel

class PurchaseItemIn(BaseModel):
    product_id: int
    quantity: float = Field(gt=0)
    unit_cost: Decimal = Field(ge=0)
    uom: Optional[Literal["piece", "pack"]] = "piece"  # pack = quantity × pack_qty للصنف


class PurchaseItemOut(PurchaseItemIn, ORMModel):
    id: int
    product_name: Optional[str] = None
    returned_quantity: float = 0
    received_quantity: float = 0  # المُستلم فعليًا (استلام جزئي متعدد)


class PurchaseOrderCreate(BaseModel):
    supplier_id: int
    warehouse_id: int
    notes: Optional[str] = None
    payment_mode: Literal["cash", "credit"] = "credit"
    safe_id: Optional[int] = None
    discount_mode: Literal["amount", "percent"] = "amount"
    discount_value: Decimal = Field(default=Decimal("0"), ge=0)
    tax_rate: Decimal = Field(default=Decimal("14"), ge=0, le=100)
    currency_id: Optional[int] = None
    # False = مسودة تُستلم لاحقًا (كليًا عبر /receive أو جزئيًا عبر /receive-partial)
    auto_receive: bool = True
    # أرقام تسلسلية للاستلام الفوري للأصناف المتتبعة: {product_id: [serials]}
    serials: Optional[Dict[int, List[str]]] = None
    items: List[PurchaseItemIn] = Field(min_length=1)


class PurchaseOrderUpdate(BaseModel):
    """تعديل أمر شراء مسودة — استبدال كامل للبيانات والبنود (لا حركة مخزون قبل الاستلام)."""
    supplier_id: int
    warehouse_id: int
    notes: Optional[str] = None
    discount_mode: Literal["amount", "percent"] = "amount"
    discount_value: Decimal = Field(default=Decimal("0"), ge=0)
    tax_rate: Decimal = Field(default=Decimal("14"), ge=0, le=100)
    currency_id: Optional[int] = None
    items: List[PurchaseItemIn] = Field(min_length=1)


class PartialReceiveItemIn(BaseModel):
    product_id: int
    quantity: float = Field(gt=0)


class PartialReceiveIn(BaseModel):
    """استلام جزئي لأمر شراء مسودة/جزئي — الكميات تُجمع على الاستلامات السابقة."""
    items: List[PartialReceiveItemIn] = Field(min_length=1)
    # أرقام تسلسلية للأصناف المتتبعة: {product_id: [serials]} — إلزامية بمقدار الكمية المستلمة
    serials: Optional[Dict[int, List[str]]] = None


class PurchaseOrderOut(ORMModel):
    id: int
    supplier_id: int
    party_name: Optional[str] = None
    warehouse_id: int
    status: str
    notes: Optional[str] = None
    total_amount: Decimal
    discount_amount: Decimal = Decimal("0")
    tax_amount: Decimal = Decimal("0")
    currency_id: Optional[int] = None
    currency_code: Optional[str] = None
    exchange_rate: Optional[Decimal] = None
    foreign_total: Optional[Decimal] = None
    created_at: datetime
    items: List[PurchaseItemOut]
    paid_amount: Optional[Decimal] = None
    balance_due: Optional[Decimal] = None
    payment_status: Optional[str] = None  # paid | partial | unpaid (None while draft/cancelled)
