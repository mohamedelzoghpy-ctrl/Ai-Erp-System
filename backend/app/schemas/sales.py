"""Sales-order and point-of-sale schemas."""

from datetime import date, datetime
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from .common import ORMModel
from .payments import PaymentMethod

class ConfirmOptions(BaseModel):
    """خيارات تأكيد أمر البيع — البيع من لوطات منتهية يتطلب مديرًا."""
    allow_expired: bool = False
    # أرقام تسلسلية للأصناف المتتبعة: {product_id: [serials]} — الغياب = اختيار آلي من المتاح
    serials: Optional[Dict[int, List[str]]] = None


class SalesItemIn(BaseModel):
    product_id: int
    quantity: float = Field(ge=1)
    unit_price: Optional[Decimal] = Field(
        default=None, ge=0, description="Defaults to the product's current sale price."
    )
    uom: Optional[Literal["piece", "pack"]] = "piece"  # pack = quantity × pack_qty


class SalesItemOut(ORMModel):
    id: int
    product_id: int
    quantity: float
    unit_price: Decimal
    product_name: Optional[str] = None
    returned_quantity: float = 0


class SalesOrderCreate(BaseModel):
    customer_id: int
    warehouse_id: int
    notes: Optional[str] = None
    rep_id: Optional[int] = None  # مندوب المبيعات المسجل على الفاتورة
    lead_id: Optional[int] = None  # القائد الذي ولّد هذا العرض/الأوردر (CRM)
    safe_id: Optional[int] = None  # اسم الخزينة المقترحة لتحصيل الفاتورة
    tax_rate: Decimal = Field(default=Decimal("0"), ge=0, le=100)  # ضريبة القيمة المضافة %
    currency_id: Optional[int] = None  # عملة الفاتورة (اختياري — الافتراضي جنيه)
    document_type: Optional[Literal["order", "quotation"]] = "order"  # عرض سعر = لا مخزون ولا تأكيد
    discount_mode: Optional[Literal["amount", "percent"]] = "amount"
    discount_value: Optional[Decimal] = Field(default=None, ge=0)
    required_date: Optional[date] = None  # تاريخ حاجة العميل — أساس دلاء MRP الزمني
    items: List[SalesItemIn] = Field(min_length=1)


class SalesOrderOut(ORMModel):
    id: int
    customer_id: int
    party_name: Optional[str] = None
    warehouse_id: int
    status: str
    required_date: Optional[date] = None
    discount_amount: Optional[Decimal] = None
    notes: Optional[str] = None
    rep_id: Optional[int] = None
    lead_id: Optional[int] = None
    rep_name: Optional[str] = None
    safe_id: Optional[int] = None
    safe_name: Optional[str] = None
    total_amount: Decimal
    subtotal: Optional[Decimal] = None  # الصافي قبل الضريبة (NULL للأوامر القديمة)
    tax_rate: Decimal = Decimal("0")
    tax_amount: Decimal = Decimal("0")
    currency_id: Optional[int] = None
    currency_code: Optional[str] = None
    exchange_rate: Optional[Decimal] = None
    foreign_total: Optional[Decimal] = None
    created_by_name: Optional[str] = None
    created_at: datetime
    items: List[SalesItemOut]
    paid_amount: Optional[Decimal] = None
    balance_due: Optional[Decimal] = None
    payment_status: Optional[str] = None
    reserved: Optional[bool] = None  # مسودة محجوزة مخزونها صراحةً (م3)


class PosItem(BaseModel):
    product_id: int
    quantity: float = Field(ge=1)


class PosPaymentLeg(BaseModel):
    """سطر دفع في الفاتورة المقسّمة (نقدًا + فيزا/محفظة في نفس الفاتورة)."""
    method: PaymentMethod = "cash"
    amount: Decimal = Field(gt=0)
    safe_id: Optional[int] = None
    bank_id: Optional[int] = None


class PosCheckout(BaseModel):
    warehouse_id: int
    customer_id: Optional[int] = Field(default=None, description="Omit for a walk-in cash customer (must pay in full).")
    rep_id: Optional[int] = Field(default=None, description="مندوب المبيعات المسجل على الفاتورة.")
    items: List[SalesItemIn] = Field(min_length=1)
    amount_paid: Optional[Decimal] = Field(default=None, ge=0, description="Defaults to the full total.")
    method: PaymentMethod = "cash"
    safe_id: Optional[int] = Field(default=None, description="الخزنة التي تستقبل النقدية (تُقيّد تلقائيًا).")
    bank_id: Optional[int] = Field(default=None, description="الحساب البنكي الذي يستقبل المبلغ (بديل الخزنة).")
    tax_rate: Decimal = Field(default=Decimal("0"), ge=0, le=100, description="ضريبة القيمة المضافة %")
    payments: Optional[List[PosPaymentLeg]] = Field(default=None, max_length=4,
        description="دفع مقسّم: مجموع الأسطر = المدفوع (تتجاهل method/amount_paid/safe/bank المفردة)")
    cost_center_id: Optional[int] = Field(default=None, description="مركز التكلفة — يُمرَّر لقيود البيع والـ COGS والصندوق.")
    notes: Optional[str] = None


class PosReceipt(BaseModel):
    order_id: int
    customer_id: int
    customer_name: str
    total: Decimal
    paid: Decimal
    balance_due: Decimal
    payment_id: Optional[int] = None
