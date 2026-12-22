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


class IncomingStockCreate(BaseModel):
    branch_id: int = Field(gt=0)
    warehouse_id: int = Field(gt=0)
    product_id: int = Field(gt=0)
    quantity: Decimal = Field(ge=1, max_digits=12, decimal_places=3)
    note: Optional[str] = Field(default=None, max_length=200)
    serials: List[str] = Field(default_factory=list, max_length=500)


class OutgoingStockCreate(BaseModel):
    branch_id: int = Field(gt=0)
    warehouse_id: int = Field(gt=0)
    product_id: int = Field(gt=0)
    quantity: Decimal = Field(ge=1, max_digits=12, decimal_places=3)
    note: Optional[str] = Field(default=None, max_length=200)
    serials: List[str] = Field(default_factory=list, max_length=500)


class OutgoingStockOut(BaseModel):
    reference: str
    branch_id: int
    branch_name: str
    warehouse_id: int
    warehouse_name: str
    product_id: int
    product_name: str
    sku: str
    quantity: float
    unit_cost: Optional[Decimal] = None
    total_cost: Optional[Decimal] = None
    reason: str
    created_at: datetime


class IncomingStockOut(BaseModel):
    reference: str
    branch_id: int
    branch_name: str
    warehouse_id: int
    warehouse_name: str
    product_id: int
    product_name: str
    sku: str
    quantity: float
    unit_cost: Optional[Decimal] = None
    total_cost: Optional[Decimal] = None
    reason: str
    created_at: datetime
    qc_pending: bool = False


class StockDocumentLineUpdate(BaseModel):
    movement_id: Optional[int] = Field(default=None, gt=0)
    product_id: int = Field(gt=0)
    quantity: Decimal = Field(ge=1, max_digits=12, decimal_places=3)
    serials: List[str] = Field(default_factory=list, max_length=500)


class StockDocumentLineOut(BaseModel):
    movement_id: int
    product_id: int
    product_name: str
    sku: str
    quantity: float
    warehouse_balance: Optional[float] = None
    unit_cost: Optional[Decimal] = None
    total_cost: Optional[Decimal] = None
    serials: List[str] = Field(default_factory=list)


class StockDocumentOut(BaseModel):
    id: int
    reference: str
    branch_id: int
    branch_name: str
    warehouse_id: int
    warehouse_name: str
    product_id: int
    product_name: str
    sku: str
    quantity: float
    reason: str
    created_at: datetime
    qc_pending: bool = False
    unit_cost: Optional[Decimal] = None
    total_cost: Optional[Decimal] = None
    warehouse_balance: Optional[float] = None
    items: List[StockDocumentLineOut] = Field(default_factory=list)


class StockDocumentUpdate(BaseModel):
    quantity: Optional[Decimal] = Field(default=None, ge=1, max_digits=12, decimal_places=3)
    product_id: Optional[int] = Field(default=None, gt=0)
    items: Optional[List[StockDocumentLineUpdate]] = Field(default=None, min_length=1, max_length=100)
    note: Optional[str] = Field(default=None, max_length=200)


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
    quantity: Decimal = Field(ge=1, max_digits=12, decimal_places=3)


class _TransferFields(BaseModel):
    from_warehouse_id: int
    to_warehouse_id: int
    notes: Optional[str] = None
    valuation: Optional[str] = "cost"  # cost / sale


class TransferCreate(_TransferFields):
    items: List[TransferItemIn] = Field(min_length=1, max_length=500)


class TransferEditItemIn(BaseModel):
    product_id: int
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)


class TransferEdit(_TransferFields):
    # Accepted amount can be below one after a partial return.
    items: List[TransferEditItemIn] = Field(min_length=1, max_length=500)


class TransferReceiveItemIn(BaseModel):
    product_id: int
    quantity: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=3)  # المقبول ويضاف إلى مخزن الوجهة
    rejected_quantity: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=3)  # المرفوض ويعاد إلى المصدر


class TransferReceiveIn(BaseModel):
    """استلام تحويل قائم في الطريق — ما لم يبت فيه يبقى في الطريق."""
    items: Optional[List[TransferReceiveItemIn]] = None


class TransferItemOut(ORMModel):
    product_id: int
    sku: Optional[str] = None
    product_name: Optional[str] = None
    quantity: float
    received_quantity: float = 0  # ما وصل مخزن الهدف
    rejected_quantity: float = 0  # ما رُفض وأُعيد للمصدر


class TransferTraceOut(ORMModel):
    product_id: int
    allocations: list[dict]


class TransferOut(ORMModel):
    traces: list[TransferTraceOut] = Field(default_factory=list)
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
