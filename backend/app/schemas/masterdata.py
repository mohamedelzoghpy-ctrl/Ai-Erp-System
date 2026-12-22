"""Master-data schemas: departments, sales reps, warehouses, safes, banks, parties, products, barcodes."""

from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, Field

from ..permissions import field_mask_validator
from .common import ORMModel

class DepartmentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    description: Optional[str] = None
    is_active: bool = True


class DepartmentOut(ORMModel):
    id: int
    company_id: int
    name: str
    code: str
    description: Optional[str] = None
    is_active: bool
    created_at: datetime


class SalesRepCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    phone: Optional[str] = Field(default=None, max_length=40)
    branch_ids: List[int] = Field(default_factory=list)
    commission_percent: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    is_active: bool = True


class SalesRepUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    phone: Optional[str] = Field(default=None, max_length=40)
    branch_ids: Optional[List[int]] = None
    commission_percent: Optional[Decimal] = Field(default=None, ge=0, le=100)
    is_active: Optional[bool] = None


class SalesRepOut(ORMModel):
    user_id: Optional[int] = None
    username: Optional[str] = None
    id: int
    company_id: int
    name: str
    code: str
    phone: Optional[str] = None
    branch_ids: List[int] = []
    commission_percent: Decimal
    is_active: bool
    created_at: datetime


class WarehouseBase(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    code: str = Field(min_length=1, max_length=50)
    location: Optional[str] = None
    is_active: bool = True
    is_transit: bool = False  # المخزن العابر (يُنشأ آليًا — لا يظهر بقوائم التشغيل)


class WarehouseCreate(WarehouseBase):
    code: Optional[str] = None  # type: ignore
    branch_id: Optional[int] = None


class WarehouseUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    location: Optional[str] = None
    is_active: Optional[bool] = None


class WarehouseOut(WarehouseBase, ORMModel):
    id: int
    branch_id: int
    created_at: datetime


class SafeBase(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    code: str = Field(min_length=1, max_length=50)
    branch_id: int
    is_active: bool = True


class SafeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    branch_id: Optional[int] = None
    is_active: bool = True
    opening_balance: Decimal = Field(default=Decimal("0"), ge=0)


class SafeUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    branch_id: Optional[int] = None
    is_active: Optional[bool] = None


class SafeOut(SafeBase, ORMModel):
    id: int
    balance: Decimal
    created_at: datetime


class BankBase(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    code: str = Field(min_length=1, max_length=50)
    account_number: Optional[str] = None
    is_active: bool = True


class BankCreate(BankBase):
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    opening_balance: Decimal = Field(default=Decimal("0"), ge=0)
    branch_id: Optional[int] = None  # NULL = الشركة ككل


class BankUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    account_number: Optional[str] = None
    is_active: Optional[bool] = None


class BankOut(BankBase, ORMModel):
    id: int
    balance: Decimal
    branch_id: Optional[int] = None
    branch_name: Optional[str] = None
    created_at: datetime


class PartyBase(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    code: Optional[str] = Field(default=None, max_length=50)  # auto-generated when empty
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    is_active: bool = True
    opening_balance: Decimal = Field(default=Decimal("0"), ge=0)


class PartyUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    is_active: Optional[bool] = None
    opening_balance: Optional[Decimal] = Field(default=None, ge=0)


class SupplierCreate(PartyBase):
    tax_registration_number: Optional[str] = Field(default=None, max_length=50, description="الرقم الضريبي (فواتير المنظومة)")
    credit_limit: Optional[Decimal] = Field(default=None, ge=0, description="سقف المديونية للمورد (NULL = بلا سقف)")


class SupplierUpdate(PartyUpdate):
    credit_limit: Optional[Decimal] = Field(default=None, ge=0)


class SupplierOut(PartyBase, ORMModel):
    tax_registration_number: Optional[str] = None
    credit_limit: Optional[Decimal] = None
    id: int
    created_at: datetime
    balance: Optional[Decimal] = Decimal("0")  # what we owe the supplier — يُقنَّع لمن لا يملك صلاحية العرض

    from pydantic import field_validator as _fv2

    _mask_balance = _fv2("balance", mode="before")(
        field_mask_validator("Supplier", "balance")
    )


class CustomerCreate(PartyBase):
    city: Optional[str] = Field(default=None, max_length=80, description="المدينة (اختياري)")
    governorate: Optional[str] = Field(default=None, max_length=80, description="المحافظة (اختياري)")
    credit_limit: Optional[Decimal] = Field(default=None, ge=0, description="الحد الائتماني — اتركه فارغًا لبلا حد")
    tax_registration_number: Optional[str] = Field(default=None, max_length=50, description="الرقم الضريبي للعميل (فواتير B2B)")
    price_list_id: Optional[int] = Field(default=None, description="قائمة أسعار العميل (تتجاوز سعر البيع العام)")


class CustomerUpdate(PartyUpdate):
    city: Optional[str] = Field(default=None, max_length=80)
    governorate: Optional[str] = Field(default=None, max_length=80)
    credit_limit: Optional[Decimal] = Field(default=None, ge=0)
    tax_registration_number: Optional[str] = Field(default=None, max_length=50)
    price_list_id: Optional[int] = None


class CustomerOut(PartyBase, ORMModel):
    id: int
    created_at: datetime
    city: Optional[str] = None
    governorate: Optional[str] = None
    credit_limit: Optional[Decimal] = None
    tax_registration_number: Optional[str] = None
    price_list_id: Optional[int] = None
    price_list_name: Optional[str] = None
    balance: Optional[Decimal] = Decimal("0")  # what the customer owes us — يُقنَّع لمن لا يملك صلاحية العرض

    from pydantic import field_validator as _fv3

    _mask_balance = _fv3("balance", mode="before")(
        field_mask_validator("Customer", "balance")
    )


class ProductBase(BaseModel):
    sku: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=200)
    description: Optional[str] = None
    unit: str = "piece"
    cost_price: Decimal = Field(default=Decimal("0"), ge=0)
    sale_price: Decimal = Field(default=Decimal("0"), ge=0)
    reorder_level: int = Field(default=0, ge=0)
    # التخطيط الزمني (MRP): زمن التسليم + أرضية كمية التوريد/الإنتاج
    lead_time_days: int = Field(default=0, ge=0)
    min_order_qty: Decimal = Field(default=Decimal("0"), ge=0)
    pack_qty: Decimal = Field(default=Decimal("1"), ge=0)
    pack_name: Optional[str] = Field(default=None, max_length=30)
    # مادة حساسة: مع بوابة PO_QC_GATE يستقبل لوطها «بانتظار الفحص» ولا يُصرف حتى الاعتماد
    qc_required: bool = False
    # تتبع أرقام تسلسلية: الاستلام يسجل الأرقام والبيع يربط رقمًا محددًا
    serial_tracking: bool = False
    # Backflush: تأكيد الإنتاج يصرف الخامات آليًا بالقائمة (بدون صرف مسبق)
    backflush_enabled: bool = False
    warranty_months: Optional[int] = Field(default=None, ge=0, le=120)
    is_active: bool = True
    warehouse_id: Optional[int] = None
    supplier_id: Optional[int] = None
    # صورة من رابط إنترنت (الملفات المرفوعة تُحفظ بالبايتات وتُصدَر عبر /products/{id}/image)
    image_url: Optional[str] = Field(default=None, max_length=500)


class ProductCreate(ProductBase):
    sku: Optional[str] = Field(default=None, min_length=1, max_length=60)
    # Opening balance only; afterwards quantity changes via purchases/sales/adjustments.
    quantity: float = Field(default=0, ge=0)


class ProductUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = None
    unit: Optional[str] = None
    cost_price: Optional[Decimal] = Field(default=None, ge=0)
    sale_price: Optional[Decimal] = Field(default=None, ge=0)
    reorder_level: Optional[int] = Field(default=None, ge=0)
    lead_time_days: Optional[int] = Field(default=None, ge=0)
    min_order_qty: Optional[Decimal] = Field(default=None, ge=0)
    backflush_enabled: Optional[bool] = None
    qc_required: Optional[bool] = None
    serial_tracking: Optional[bool] = None
    warranty_months: Optional[int] = Field(default=None, ge=0, le=120)
    is_active: Optional[bool] = None
    warehouse_id: Optional[int] = None
    supplier_id: Optional[int] = None
    image_url: Optional[str] = Field(default=None, max_length=500)


class ProductOut(ProductBase, ORMModel):
    warehouse_min_level: Optional[float] = None  # حد المخزن الخاص (مع stock_warehouse_id)
    warehouse_max_level: Optional[float] = None  # حد أقصى (min-max) لنفس المخزن
    id: int
    quantity: float  # total over all warehouses
    warehouse_quantity: Optional[float] = None  # only when the list was asked for one warehouse (?stock_warehouse_id=)
    warehouse_available_to_issue: Optional[float] = None  # مخزون المخزن ناقص حجوزات التحويل المعلقة
    image_uploaded: bool = False
    created_at: datetime
    # حسابات التوفر (م3): متاح للبيع = الرصيد − الحجوزات الصريحة · بانتظار التسليم = المؤكدة غير المسلّمة
    available_to_promise: Optional[float] = None
    reserved: Optional[float] = None
    awaiting_delivery: Optional[float] = None
    # حقل حساس: يُقنَّع (None) لمن لا يملك inventory.product.cost_view
    cost_price: Optional[Decimal] = None

    from pydantic import field_validator as _fv

    _mask_cost_price = _fv("cost_price", mode="before")(
        field_mask_validator("Product", "cost_price")
    )


class ProductStockOut(BaseModel):
    warehouse_id: int
    warehouse_name: str
    quantity: float
    min_level: Optional[float] = None  # حد الطلب الأدنى الخاص بالمخزن (NULL = يستخدم العام)
    max_level: Optional[float] = None  # حد أقصى (min-max): يقود اقتراحات الشراء عند ضبطه


class ProductBarcodeIn(BaseModel):
    barcode: str = Field(min_length=1, max_length=64)
    pack_qty: Decimal = Field(default=Decimal("1"), gt=0)


class ProductBarcodeOut(ORMModel):
    id: int
    product_id: int
    barcode: str
    pack_qty: Decimal
