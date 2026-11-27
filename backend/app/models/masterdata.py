"""Master data models: currencies, price lists, sales reps, warehouses, suppliers, customers and products."""

from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import relationship

from ..database import Base
from .common import TenantOwned


class Currency(TenantOwned, Base):
    """عملة أجنبية بسعر صرفها مقابل الجنيه (العملة الأساسية للنظام).

    الدفاتر والتقارير بالجنيه دائمًا؛ العملة تُخزن على المستند مع سعر الصرف
    لحظة إصداره، وفروق الصرف عند السداد تُرحّل آليًا في 4240/5350."""
    __tablename__ = "currencies"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_currency_company_code"),)

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(3), nullable=False, index=True)   # USD / EUR / SAR
    name = Column(String(60), nullable=False)
    rate = Column(Numeric(14, 6), nullable=False, default=1, server_default="1")  # EGP لكل 1 وحدة
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    updated_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PriceList(TenantOwned, Base):
    """قائمة أسعار (جملة/موزع/خاص): أسعار بديلة لصنف معين تُطبَّق على عملاء مرتبطين بها."""
    __tablename__ = "price_lists"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_price_list_company_name"),)

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    notes = Column(String(255), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    items = relationship("PriceListItem", back_populates="price_list", cascade="all, delete-orphan")


class PriceListItem(TenantOwned, Base):
    """سعر صنف داخل قائمة — يُستبدل به سعر البيع العام لحامل القائمة."""
    __tablename__ = "price_list_items"
    __table_args__ = (UniqueConstraint("price_list_id", "product_id", name="uq_price_list_item"),)

    id = Column(Integer, primary_key=True, index=True)
    price_list_id = Column(Integer, ForeignKey("price_lists.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    unit_price = Column(Numeric(12, 2), nullable=False)

    price_list = relationship("PriceList", back_populates="items")


class SalesRep(TenantOwned, Base):
    __tablename__ = "sales_reps"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False, index=True)
    code = Column(String(50), nullable=False, index=True)
    phone = Column(String(40), nullable=True)
    commission_percent = Column(Numeric(5, 2), nullable=False, default=0, server_default="0")
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    # حساب دخول تطبيق المندوب: مستخدم staff مرتبط بهذا المندوب (علاقة 1:1)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, unique=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    branch_access = relationship("SalesRepBranchAccess", back_populates="rep", cascade="all, delete-orphan")
    devices = relationship("RepDevice", back_populates="rep", cascade="all, delete-orphan")
    notifications = relationship("RepNotification", back_populates="rep", cascade="all, delete-orphan")


class RepDevice(TenantOwned, Base):
    """جهاز موبايل لمندوب (توكن FCM) — لتطبيق المندوبين."""
    __tablename__ = "rep_devices"
    __table_args__ = (UniqueConstraint("rep_id", "fcm_token", name="uq_rep_device_token"),)

    id = Column(Integer, primary_key=True, index=True)
    rep_id = Column(Integer, ForeignKey("sales_reps.id", ondelete="CASCADE"), nullable=False, index=True)
    fcm_token = Column(String(255), nullable=False)
    platform = Column(String(10), nullable=False, default="android", server_default="android")  # android | ios
    last_seen_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    rep = relationship("SalesRep", back_populates="devices")


class RepNotification(TenantOwned, Base):
    """صندوق تنبيهات المندوب (يُقرأ من التطبيق) + يُدفع FCM عند توفره."""
    __tablename__ = "rep_notifications"
    __table_args__ = (Index("ix_rep_notif_rep_read", "company_id", "rep_id", "read_at"),)

    id = Column(Integer, primary_key=True, index=True)
    rep_id = Column(Integer, ForeignKey("sales_reps.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(30), nullable=False, default="general", server_default="general")  # order_confirmed | payment | general
    title = Column(String(150), nullable=False)
    body = Column(String(500), nullable=False)
    ref_id = Column(Integer, nullable=True)  # مثلاً رقم أمر البيع
    read_at = Column(DateTime(timezone=True), nullable=True)
    pushed = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    rep = relationship("SalesRep", back_populates="notifications")


class SalesRepBranchAccess(Base):
    __tablename__ = "sales_rep_branch_access"
    __table_args__ = (UniqueConstraint("rep_id", "branch_id", name="uq_sales_rep_branch_access"),)

    id = Column(Integer, primary_key=True, index=True)
    rep_id = Column(Integer, ForeignKey("sales_reps.id", ondelete="CASCADE"), nullable=False, index=True)
    branch_id = Column(Integer, ForeignKey("branches.id", ondelete="CASCADE"), nullable=False, index=True)

    rep = relationship("SalesRep", back_populates="branch_access")
    branch = relationship("Branch")


class Warehouse(TenantOwned, Base):
    __tablename__ = "warehouses"
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_warehouse_company_name"),
        UniqueConstraint("company_id", "code", name="uq_warehouse_company_code"),
    )

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False, index=True)
    code = Column(String(50), nullable=False, index=True)
    branch_id = Column(Integer, ForeignKey("branches.id", ondelete="RESTRICT"), nullable=False, index=True)
    location = Column(String(255), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    # المخزن العابر: وعاء «مخزون في الطريق» للتحويلات بمرحلة نقل — يُنشأ آليًا لكل شركة
    is_transit = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    products = relationship("Product", back_populates="warehouse")
    branch = relationship("Branch", back_populates="warehouses")


class Supplier(TenantOwned, Base):
    __tablename__ = "suppliers"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_supplier_company_code"),)

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(50), nullable=False, index=True)
    name = Column(String(150), nullable=False, index=True)
    contact_person = Column(String(150), nullable=True)
    phone = Column(String(50), nullable=True)
    email = Column(String(150), nullable=True)
    address = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    # الرقم الضريبي للمورد (فواتير الشراء الواردة من المنظومة B2B)
    tax_registration_number = Column(String(50), nullable=True)
    # Account in Chart of Accounts for this supplier
    chart_account_id = Column(Integer, ForeignKey("chart_accounts.id"), nullable=True, index=True)
    # What the party owed / was owed before this system was used (negative = credit in their favour).
    opening_balance = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    # الحد الائتماني للمورد: سقف المستحقات المسموح تراكمها دون سداد (NULL = بلا حد)
    credit_limit = Column(Numeric(14, 2), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    products = relationship("Product", back_populates="supplier")
    chart_account = relationship("ChartAccount")


class Product(TenantOwned, Base):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("company_id", "sku", name="uq_product_company_sku"),)

    id = Column(Integer, primary_key=True, index=True)
    sku = Column(String(60), nullable=False, index=True)
    name = Column(String(200), nullable=False, index=True)
    description = Column(Text, nullable=True)
    unit = Column(String(30), nullable=False, default="piece", server_default="piece")
    cost_price = Column(Numeric(12, 2), nullable=False, default=0, server_default="0")
    sale_price = Column(Numeric(12, 2), nullable=False, default=0, server_default="0")
    quantity = Column(Numeric(12, 3), nullable=False, default=0, server_default="0")
    reorder_level = Column(Integer, nullable=False, default=0, server_default="0")
    # التخطيط الزمني (MRP): زمن التسليم بالأيام + أرضية كمية التوريد/الإنتاج
    lead_time_days = Column(Integer, nullable=False, default=0, server_default="0")
    min_order_qty = Column(Numeric(12, 3), nullable=False, default=0, server_default="0")
    # وحدة التعبئة: 1 كرتون = pack_qty قطعة (البيع والتخزين بالقطعة دائمًا)
    pack_qty = Column(Numeric(12, 3), nullable=False, default=1, server_default="1")
    pack_name = Column(String(30), nullable=True)  # اسم وحدة الحزمة (كرتون/درزن)
    # مواد حساسة: مع بوابة PO_QC_GATE يستقبل لوطها بحالة «بانتظار الفحص» ولا يُصرف حتى الاعتماد
    qc_required = Column(Boolean, nullable=False, default=False, server_default="false")
    # Backflush: تأكيد الإنتاج يصرف الخامات آليًا بالقائمة (بدون صرف مسبق) — للمنتجات أحادية المستوى
    backflush_enabled = Column(Boolean, nullable=False, default=False, server_default="false")
    # تتبع أرقام تسلسلية (موبايلات/أجهزة): الاستلام يسجل الأرقام والبيع يربط رقمًا محددًا
    serial_tracking = Column(Boolean, nullable=False, default=False, server_default="false")
    warranty_months = Column(Integer, nullable=True)  # مدة الضمان بالشهور (تقرير الضمان)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    warehouse_id = Column(Integer, ForeignKey("warehouses.id", ondelete="SET NULL"), nullable=True, index=True)
    supplier_id = Column(Integer, ForeignKey("suppliers.id", ondelete="SET NULL"), nullable=True, index=True)
    # صورة المنتج: إما رابط إنترنت (image_url) أو ملف مرفوع مباشرة (image_blob)
    image_url = Column(String(500), nullable=True)
    image_blob = Column(LargeBinary, nullable=True)
    image_mime = Column(String(50), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    warehouse = relationship("Warehouse", back_populates="products")
    supplier = relationship("Supplier", back_populates="products")

    @property
    def image_uploaded(self) -> bool:
        return self.image_blob is not None


class Customer(TenantOwned, Base):
    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_customer_company_code"),)

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(50), nullable=False, index=True)
    name = Column(String(150), nullable=False, index=True)
    contact_person = Column(String(150), nullable=True)
    phone = Column(String(50), nullable=True)
    email = Column(String(150), nullable=True)
    address = Column(Text, nullable=True)
    # المدينة والمحافظة (اختياريان) — للإضافة السريعة من نقطة البيع (طلب 2026-11-22)
    city = Column(String(80), nullable=True)
    governorate = Column(String(80), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    # Account in Chart of Accounts for this customer
    chart_account_id = Column(Integer, ForeignKey("chart_accounts.id"), nullable=True, index=True)
    # What the party owed / was owed before this system was used (negative = credit in their favour).
    opening_balance = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    # الحد الائتماني: أقصى مديونية مسموحة (NULL = بلا حد) — يُفحص عند تأكيد البيع والـ POS
    credit_limit = Column(Numeric(14, 2), nullable=True)
    # الرقم الضريبي للعميل (B2B) — يُستعمل receiver.id في الفاتورة الإلكترونية
    tax_registration_number = Column(String(50), nullable=True)
    # قائمة الأسعار الخاصة بالعميل (تتجاوز سعر البيع العام عند وجود الصنف فيها)
    price_list_id = Column(Integer, ForeignKey("price_lists.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    sales_orders = relationship("SalesOrder", back_populates="customer")
    chart_account = relationship("ChartAccount")


class ProductBarcode(TenantOwned, Base):
    """باركودات الصنف المتعددة: كل باركود يمثل وحدة (قطعة أو حزمة بمعامل تحويل)."""

    __tablename__ = "product_barcodes"
    __table_args__ = (UniqueConstraint("company_id", "barcode", name="uq_product_barcode"),)

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    barcode = Column(String(64), nullable=False, index=True)
    pack_qty = Column(Numeric(12, 3), nullable=False, default=1, server_default="1")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    product = relationship("Product")
