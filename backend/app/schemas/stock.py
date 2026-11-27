"""Stock schemas: adjustment reasons, adjustments, movements, stocktakes, serials, warehouse transfers."""

from datetime import date, datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from .common import ORMModel

class StockAdjustment(BaseModel):
    change: float = Field(description="Positive to add stock, negative to remove.")
    reason_id: int = Field(description="سبب التسوية من الكتالوج")
    note: Optional[str] = Field(default=None, max_length=200)
    reference: Optional[str] = None
    warehouse_id: Optional[int] = Field(default=None, description="Defaults to the product's own warehouse.")


class StockMovementOut(ORMModel):
    id: int
    product_id: int
    warehouse_id: Optional[int] = None
    change: float
    reason: str
    reference: Optional[str] = None
    user_id: Optional[int] = None
    reason_note: Optional[str] = None
    created_at: datetime


class AdjustmentReasonIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class AdjustmentReasonOut(ORMModel):
    id: int
    name: str
    is_active: bool


class StocktakeCreate(BaseModel):
    warehouse_id: int
    notes: Optional[str] = None
    mode: Literal["open", "blind"] = "open"  # blind = العد بلا عرض رصيد النظام (يمنع التلويث)


class SerialOut(ORMModel):
    id: int
    product_id: int
    warehouse_id: int
    serial: str
    status: str  # in_stock | sold
    source_ref: Optional[str] = None
    sale_ref: Optional[str] = None
    received_at: Optional[datetime] = None
    sold_at: Optional[datetime] = None
    warranty_end: Optional[date] = None
    warehouse_name: Optional[str] = None


class StocktakeCount(BaseModel):
    product_id: int
    counted_qty: Optional[float] = Field(default=None, ge=0, description="null clears the count — كميات عشرية مسموحة (0.5 كجم)")


class StocktakeAddLine(BaseModel):
    product_id: int


class StocktakeCounts(BaseModel):
    counts: List[StocktakeCount] = Field(min_length=1, max_length=2000)


class StocktakeLineOut(ORMModel):
    product_id: int
    sku: Optional[str] = None
    product_name: Optional[str] = None
    system_qty: Optional[float] = None  # تُخفى في الجرد الأعمي حتى الاعتماد
    counted_qty: Optional[float] = None
    difference: Optional[float] = None


class StocktakeOut(BaseModel):
    id: int
    status: str
    mode: str = "open"
    warehouse_id: Optional[int] = None
    warehouse_name: Optional[str] = None
    notes: Optional[str] = None
    username: Optional[str] = None
    created_at: datetime
    applied_at: Optional[datetime] = None
    lines_total: int
    lines_counted: int
    lines_with_difference: int
    lines: Optional[List[StocktakeLineOut]] = None  # only in the detail view


class TransferItemIn(BaseModel):
    product_id: int
    quantity: float = Field(gt=0)


class TransferCreate(BaseModel):
    from_warehouse_id: int
    to_warehouse_id: int
    notes: Optional[str] = None
    valuation: Optional[str] = "cost"  # cost / sale
    items: List[TransferItemIn] = Field(min_length=1, max_length=500)


class TransferReceiveItemIn(BaseModel):
    product_id: int
    quantity: float = Field(gt=0)


class TransferReceiveIn(BaseModel):
    """استلام تحويل قائم في الطريق — حذف البنود يعني استلام كل المتبقي."""
    items: Optional[List[TransferReceiveItemIn]] = None


class TransferItemOut(ORMModel):
    product_id: int
    sku: Optional[str] = None
    product_name: Optional[str] = None
    quantity: float
    received_quantity: float = 0  # ما وصل مخزن الهدف (الباقي عابر)


class TransferOut(ORMModel):
    id: int
    from_warehouse_id: int
    from_warehouse_name: Optional[str] = None
    to_warehouse_id: int
    to_warehouse_name: Optional[str] = None
    notes: Optional[str] = None
    status: str = "pending"
    valuation: str = "cost"
    booked_value: Optional[Decimal] = None  # القيمة المحجوزة في «مخزون تحت النقل» 1103
    username: Optional[str] = None
    approved_by: Optional[int] = None
    approved_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None
    created_at: datetime
    items: List[TransferItemOut]
