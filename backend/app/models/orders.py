"""Trade order models: purchase orders, sales orders and production by-products."""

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


class PurchaseOrder(TenantOwned, Base):
    """Order placed with a supplier. Stock increases when status becomes 'received'."""

    __tablename__ = "purchase_orders"
    # قوائم/تقارير بالتاريخ — تدقيق 2026-11-18
    __table_args__ = (
        Index("ix_purchase_orders_company_created", "company_id", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=False, index=True)
    warehouse_id = Column(Integer, ForeignKey("warehouses.id"), nullable=False, index=True)
    status = Column(String(20), nullable=False, default="draft", server_default="draft", index=True)
    notes = Column(Text, nullable=True)
    total_amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    # تفكيك الإجمالي: يلزم عند الاستلام لترحيل ضريبة المدخلات (1145) وخصمها من قيمة المخزون
    discount_amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    tax_amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    currency_id = Column(Integer, ForeignKey("currencies.id", ondelete="SET NULL"), nullable=True)
    exchange_rate = Column(Numeric(14, 6), nullable=True)
    foreign_total = Column(Numeric(14, 2), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    supplier = relationship("Supplier")
    warehouse = relationship("Warehouse")

    @property
    def party_name(self):
        return self.supplier.name if self.supplier else None
    items = relationship("PurchaseOrderItem", back_populates="order", cascade="all, delete-orphan")
    currency = relationship("Currency")

    @property
    def currency_code(self):
        return self.currency.code if self.currency else None


class PurchaseOrderItem(TenantOwned, Base):
    __tablename__ = "purchase_order_items"

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("purchase_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    quantity = Column(Numeric(12, 3), nullable=False)
    unit_cost = Column(Numeric(12, 2), nullable=False)
    # استلام جزئي: المُستلم فعليًا من الكمية المطلوبة (استلامات متعددة)
    received_quantity = Column(Numeric(12, 3), nullable=False, default=0, server_default="0")
    # لقطة المتوسط والكمية قبل أول استلام للأمر؛ مطلوبة لعكس التكلفة المرجحة بدقة.
    cost_price_before_receipt = Column(Numeric(12, 2), nullable=True)
    stock_quantity_before_receipt = Column(Numeric(12, 3), nullable=True)
    stock_movement_id_before_receipt = Column(Integer, nullable=True)

    order = relationship("PurchaseOrder", back_populates="items")
    product = relationship("Product")
    return_items = relationship("PurchaseReturnItem", back_populates="order_item")

    @property
    def returned_quantity(self):
        return sum(r.quantity for r in self.return_items)

    @property
    def product_name(self):
        return self.product.name if self.product else None


class SalesOrder(TenantOwned, Base):
    """Order sold to a customer. Stock decreases when status becomes 'confirmed'."""

    __tablename__ = "sales_orders"
    # مزامنة أوفلاين: (شركة × مندوب × مرجع العميل) فريد — يمنع تكرار الأوامر على المزامنات المتزامنة
    __table_args__ = (
        Index(
            "uq_sales_order_client_ref", "company_id", "rep_id", "client_ref", unique=True,
            sqlite_where=text("client_ref IS NOT NULL"),
            postgresql_where=text("client_ref IS NOT NULL"),
        ),
        # قوائم/تقارير بالتاريخ — تدقيق 2026-11-18
        Index("ix_sales_orders_company_created", "company_id", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=False, index=True)
    warehouse_id = Column(Integer, ForeignKey("warehouses.id"), nullable=False, index=True)
    status = Column(String(20), nullable=False, default="draft", server_default="draft", index=True)
    notes = Column(Text, nullable=True)
    # تاريخ حاجة العميل للتسليم — أساس دلاء الجدولة في MRP الزمني (NULL = اليوم)
    required_date = Column(Date, nullable=True)
    total_amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")  # الإجمالي شامل الضريبة (مثل أوامر الشراء)
    subtotal = Column(Numeric(14, 2), nullable=True)  # الصافي قبل الضريبة (NULL للأوامر القديمة قبل نظام الـ VAT)
    tax_rate = Column(Numeric(5, 2), nullable=False, default=0, server_default="0")
    tax_amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    # العملة الأجنبية: كل أعمدة المبالغ تبقى بالجنيه — العملة وسعرها إثبات لحظة الإصدار
    currency_id = Column(Integer, ForeignKey("currencies.id", ondelete="SET NULL"), nullable=True)
    exchange_rate = Column(Numeric(14, 6), nullable=True)
    foreign_total = Column(Numeric(14, 2), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)  # NULL for orders made before this was recorded
    rep_id = Column(Integer, ForeignKey("sales_reps.id", ondelete="SET NULL"), nullable=True, index=True)
    # القائد الذي ولّد هذا الأوردر/عرض السعر (CRM م2)
    lead_id = Column(Integer, ForeignKey("crm_leads.id", ondelete="SET NULL"), nullable=True, index=True)
    # معرف يولده تطبيق المندوب لكل أوردر أوفلاين — يضمن عدم التكرار عند إعادة المزامنة
    client_ref = Column(String(64), nullable=True, index=True)
    # خصم على مستوى الأوردر (يُخصم من الإجمالي قبل الضريبة) — توثيقه عمودًا لشفافية ETA والتقارير
    discount_amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    # دورة عمولات أُدرج فيها الأوردر — يمنع احتساب العمولة مرتين
    commission_run_id = Column(Integer, nullable=True, index=True)
    safe_id = Column(Integer, ForeignKey("safes.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    customer = relationship("Customer", back_populates="sales_orders")
    warehouse = relationship("Warehouse")
    currency = relationship("Currency")

    @property
    def currency_code(self):
        return self.currency.code if self.currency else None
    creator = relationship("User", foreign_keys=[created_by])
    rep = relationship("SalesRep")
    safe = relationship("Safe")

    @property
    def rep_name(self):
        return self.rep.name if self.rep else None

    @property
    def safe_name(self):
        return self.safe.name if self.safe else None

    @property
    def created_by_name(self):
        return self.creator.username if self.creator else None

    @property
    def party_name(self):
        return self.customer.name if self.customer else None
    items = relationship("SalesOrderItem", back_populates="order", cascade="all, delete-orphan")


class ProductionByProduct(TenantOwned, Base):
    """منتج ثانوي من إنتاج الدفعة (بذور/لب/كرتون) — يُضاف للمخزن وتُخفَّض قيمته من WIP."""

    __tablename__ = "production_byproducts"

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("production_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    batch_id = Column(Integer, ForeignKey("production_batches.id", ondelete="CASCADE"), nullable=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    qty = Column(Numeric(12, 3), nullable=False)
    unit_value = Column(Numeric(12, 2), nullable=False, default=0, server_default="0")  # قيمة الوحدة المحتسبة وقت الإنتاج
    # القيمة المخصومة فعلاً من WIP = min(qty×unit_value، متبقي تكلفة الدفعة) — أساس residual صحيح
    value_applied = Column(Numeric(14, 2), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    order = relationship("ProductionOrder", back_populates="byproducts_rel")
    product = relationship("Product")


class SalesOrderItem(TenantOwned, Base):
    __tablename__ = "sales_order_items"

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("sales_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    quantity = Column(Numeric(12, 3), nullable=False)
    unit_price = Column(Numeric(12, 2), nullable=False)
    # Product cost at the time of sale, so profit reports don't change when the cost price is edited later.
    unit_cost = Column(Numeric(12, 2), nullable=False, default=0, server_default="0")
    # الكمية المُسلَّمة فعليًا (التسليم الجزئي) — المحاسبة كاملة عند التأكيد والتسليم لوجستي
    delivered_quantity = Column(Numeric(12, 3), nullable=False, default=0, server_default="0")

    order = relationship("SalesOrder", back_populates="items")
    product = relationship("Product")
    return_items = relationship("SalesReturnItem", back_populates="order_item")

    @property
    def returned_quantity(self):
        return sum(r.quantity for r in self.return_items)

    @property
    def product_name(self):
        return self.product.name if self.product else None
