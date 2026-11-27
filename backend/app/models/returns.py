"""Return and register models: sales returns, purchase returns and cashier shifts."""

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


class SalesReturn(TenantOwned, Base):
    """Goods a customer sends back: stock goes up, the customer's balance goes down by (total - refund)."""

    __tablename__ = "sales_returns"
    __table_args__ = (
        CheckConstraint("refund_amount >= 0 AND refund_amount <= total_amount", name="ck_sales_return_refund"),
        Index("ix_sales_returns_company_created", "company_id", "created_at"),
        UniqueConstraint("company_id", "idempotency_key", name="uq_sales_returns_company_idempotency"),
    )

    id = Column(Integer, primary_key=True, index=True)
    idempotency_key = Column(String(128), nullable=True)
    request_fingerprint = Column(String(64), nullable=True)
    order_id = Column(Integer, ForeignKey("sales_orders.id"), nullable=True, index=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=True, index=True)
    warehouse_id = Column(Integer, ForeignKey("warehouses.id"), nullable=False)
    total_amount = Column(Numeric(14, 2), nullable=False)
    # الضريبة وحصة الخصم: عكس الإقرار الضريبي على المرتجع المرتبط بأمر (2130 / توزيع الخصم) —
    # أثر رصيد الطرف = total − discount_share + tax − refund (يطابق قيد الإشعار الدائن)
    tax_rate = Column(Numeric(5, 2), nullable=False, default=0, server_default="0")
    tax_amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    discount_share = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    refund_amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")  # cash given back now
    method = Column(String(20), nullable=False, default="cash", server_default="cash")
    notes = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    rep_id = Column(Integer, ForeignKey("sales_reps.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    order = relationship("SalesOrder")
    customer = relationship("Customer")
    rep = relationship("SalesRep")
    items = relationship("SalesReturnItem", back_populates="ret", cascade="all, delete-orphan")

    @property
    def gross_amount(self) -> Decimal:
        """أثر المرتجع على رصيد العميل: الإجمالي − حصة الخصم + الضريبة (يطابق قيد الإشعار الدائن)."""
        return (
            Decimal(str(self.total_amount or 0))
            - Decimal(str(self.discount_share or 0))
            + Decimal(str(self.tax_amount or 0))
        ).quantize(Decimal("0.01"))

    kind = "sales"

    @property
    def rep_name(self):
        return self.rep.name if self.rep else None

    @property
    def party_id(self):
        return self.customer_id

    @property
    def party_name(self):
        return self.customer.name if self.customer else None
    # دورة العمولات التي احتسبت هذا المرتجع — يمنع الخصم المزدوج من العمولة
    commission_run_id = Column(Integer, nullable=True, index=True)


class SalesReturnItem(TenantOwned, Base):
    __tablename__ = "sales_return_items"

    id = Column(Integer, primary_key=True, index=True)
    return_id = Column(Integer, ForeignKey("sales_returns.id", ondelete="CASCADE"), nullable=False, index=True)
    order_item_id = Column(Integer, ForeignKey("sales_order_items.id"), nullable=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    quantity = Column(Numeric(12, 3), nullable=False)
    unit_price = Column(Numeric(12, 2), nullable=False)

    ret = relationship("SalesReturn", back_populates="items")
    order_item = relationship("SalesOrderItem", back_populates="return_items")
    product = relationship("Product")

    @property
    def product_name(self):
        return self.product.name if self.product else None


class PurchaseReturn(TenantOwned, Base):
    """Goods sent back to a supplier: stock goes down, what we owe the supplier goes down by (total - refund)."""

    __tablename__ = "purchase_returns"
    __table_args__ = (
        CheckConstraint("refund_amount >= 0 AND refund_amount <= total_amount", name="ck_purchase_return_refund"),
        UniqueConstraint("company_id", "idempotency_key", name="uq_purchase_returns_company_idempotency"),
    )

    id = Column(Integer, primary_key=True, index=True)
    idempotency_key = Column(String(128), nullable=True)
    request_fingerprint = Column(String(64), nullable=True)
    order_id = Column(Integer, ForeignKey("purchase_orders.id"), nullable=True, index=True)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=True, index=True)
    warehouse_id = Column(Integer, ForeignKey("warehouses.id"), nullable=False)
    total_amount = Column(Numeric(14, 2), nullable=False)
    # الضريبة وحصة الخصم: عكس مدخلات 1145 وحصة المورد على المرتجع المرتبط بأمر مستلم
    tax_rate = Column(Numeric(5, 2), nullable=False, default=0, server_default="0")
    tax_amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    discount_share = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    refund_amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")  # cash received back now
    method = Column(String(20), nullable=False, default="cash", server_default="cash")
    notes = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    order = relationship("PurchaseOrder")
    supplier = relationship("Supplier")
    items = relationship("PurchaseReturnItem", back_populates="ret", cascade="all, delete-orphan")

    @property
    def gross_amount(self) -> Decimal:
        """أثر المرتجع على رصيد المورد: الإجمالي − حصة الخصم + الضريبة (يطابق قيد الإشعار المدين)."""
        return (
            Decimal(str(self.total_amount or 0))
            - Decimal(str(self.discount_share or 0))
            + Decimal(str(self.tax_amount or 0))
        ).quantize(Decimal("0.01"))

    kind = "purchase"

    @property
    def party_id(self):
        return self.supplier_id

    @property
    def party_name(self):
        return self.supplier.name if self.supplier else None


class PurchaseReturnItem(TenantOwned, Base):
    __tablename__ = "purchase_return_items"

    id = Column(Integer, primary_key=True, index=True)
    return_id = Column(Integer, ForeignKey("purchase_returns.id", ondelete="CASCADE"), nullable=False, index=True)
    order_item_id = Column(Integer, ForeignKey("purchase_order_items.id"), nullable=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    quantity = Column(Numeric(12, 3), nullable=False)
    unit_price = Column(Numeric(12, 2), nullable=False)  # the order line's unit cost

    ret = relationship("PurchaseReturn", back_populates="items")
    order_item = relationship("PurchaseOrderItem", back_populates="return_items")
    product = relationship("Product")

    @property
    def product_name(self):
        return self.product.name if self.product else None


class Shift(TenantOwned, Base):
    """A cashier's drawer session. Expected cash is derived from the cash movements the user recorded while it was open."""

    __tablename__ = "shifts"
    __table_args__ = (
        Index("uq_shift_one_open_per_user", "user_id", unique=True, postgresql_where=text("status = 'open'"), sqlite_where=text("status = 'open'")),
        CheckConstraint("opening_cash >= 0", name="ck_shift_opening_cash"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    username = Column(String(60), nullable=False)
    status = Column(String(10), nullable=False, default="open", server_default="open", index=True)  # open | closed
    opened_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    opening_cash = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    closed_at = Column(DateTime(timezone=True), nullable=True)
    closed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    # frozen at close
    cash_in = Column(Numeric(14, 2), nullable=True)
    cash_out = Column(Numeric(14, 2), nullable=True)
    cash_refunds_in = Column(Numeric(14, 2), nullable=True)  # cash received back from suppliers (purchase returns)
    cash_refunds_out = Column(Numeric(14, 2), nullable=True)  # cash handed back to customers (sales returns)
    other_methods_in = Column(Numeric(14, 2), nullable=True)
    expected_cash = Column(Numeric(14, 2), nullable=True)
    counted_cash = Column(Numeric(14, 2), nullable=True)
    difference = Column(Numeric(14, 2), nullable=True)  # counted - expected (negative = shortage)
    notes = Column(Text, nullable=True)
