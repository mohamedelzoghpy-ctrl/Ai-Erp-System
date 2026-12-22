"""Stock models: movements, per-warehouse stock, lots, transfers, reservations, stocktakes and serials."""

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


class StockMovement(TenantOwned, Base):
    """Audit trail of every quantity change on a product."""

    __tablename__ = "stock_movements"
    # دفتر الحركة الزمني: تصفية بالفترة — تدقيق 2026-11-18
    __table_args__ = (
        Index("ix_stock_movements_company_created", "company_id", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    warehouse_id = Column(Integer, ForeignKey("warehouses.id"), nullable=True, index=True)
    change = Column(Numeric(12, 3), nullable=False)  # positive = in, negative = out
    reason = Column(String(30), nullable=False)  # purchase_receipt | sale | adjustment | sales_return | purchase_return
    reference = Column(String(60), nullable=True)  # e.g. "PO-12", "SO-7"
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reason_note = Column(String(200), nullable=True)  # سبب التسوية / ملاحظة
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    product = relationship("Product")


class AdjustmentReason(TenantOwned, Base):
    """كتالوج أسباب تسوية المخزون (تالف / فرق جرد / هدية...)."""

    __tablename__ = "adjustment_reasons"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_adjustment_reason"),)

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")


class StockLot(TenantOwned, Base):
    """لوطات الخامات لكل (منتج × مخزن): استلامات الشراء أو يدوية — أساس التتبع العكسي."""

    __tablename__ = "stock_lots"
    __table_args__ = (
        UniqueConstraint("company_id", "product_id", "warehouse_id", "lot_code", name="uq_stock_lot_code"),
    )

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    warehouse_id = Column(Integer, ForeignKey("warehouses.id"), nullable=True, index=True)
    lot_code = Column(String(60), nullable=False)
    source = Column(String(20), nullable=False, default="manual", server_default="manual")  # purchase | opening | manual
    reference = Column(String(80), nullable=True)  # رقم المستند (أمر الشراء مثلاً)
    expiry_date = Column(Date, nullable=True)
    qty_received = Column(Numeric(12, 3), nullable=False, default=0, server_default="0")
    qty_remaining = Column(Numeric(12, 3), nullable=False, default=0, server_default="0")
    # فحص جودة الاستلام (PO_QC_GATE): passed | pending | failed — pending يمنع الصرف
    qc_status = Column(String(20), nullable=False, default="passed", server_default="passed", index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    product = relationship("Product")
    warehouse = relationship("Warehouse")


class ConsumptionLot(TenantOwned, Base):
    """تخصيص صرف الخامات على اللوطات (FIFO) — يربط أمر التصنيع بالوط الذي استُهلك."""

    __tablename__ = "consumption_lots"
    __table_args__ = (
        UniqueConstraint("order_id", "component_id", "lot_id", name="uq_consumption_lot"),
    )

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("production_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    component_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    lot_id = Column(Integer, ForeignKey("stock_lots.id"), nullable=False, index=True)
    qty = Column(Numeric(12, 3), nullable=False)

    order = relationship("ProductionOrder")
    lot = relationship("StockLot")


class Stocktake(TenantOwned, Base):
    """A physical count of stock. Lines snapshot the system quantity; applying turns count differences into adjustments."""

    __tablename__ = "stocktakes"

    id = Column(Integer, primary_key=True, index=True)
    status = Column(String(10), nullable=False, default="open", server_default="open", index=True)  # open | review | applied | cancelled
    # الجرد الأعمي: العد بلا عرض رصيد النظام (يمنع التلويث) — الأرصدة والفروق تظهر بعد الاعتماد فقط
    mode = Column(String(10), nullable=False, server_default="open")  # open | blind
    warehouse_id = Column(Integer, ForeignKey("warehouses.id"), nullable=True)  # NULL = all products
    notes = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    username = Column(String(60), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    applied_at = Column(DateTime(timezone=True), nullable=True)
    applied_by = Column(Integer, ForeignKey("users.id"), nullable=True)

    warehouse = relationship("Warehouse")
    lines = relationship("StocktakeLine", back_populates="stocktake", cascade="all, delete-orphan", order_by="StocktakeLine.id")


class StocktakeLine(TenantOwned, Base):
    __tablename__ = "stocktake_lines"
    __table_args__ = (
        UniqueConstraint("stocktake_id", "product_id", name="uq_stocktake_line_product"),
        CheckConstraint("counted_qty IS NULL OR counted_qty >= 0", name="ck_stocktake_counted"),
    )

    id = Column(Integer, primary_key=True, index=True)
    stocktake_id = Column(Integer, ForeignKey("stocktakes.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    system_qty = Column(Numeric(12, 3), nullable=False)  # quantity when the sheet was created
    counted_qty = Column(Numeric(12, 3), nullable=True)  # NULL = not counted (left untouched when applying)

    stocktake = relationship("Stocktake", back_populates="lines")
    product = relationship("Product")

    @property
    def sku(self):
        return self.product.sku if self.product else None

    @property
    def product_name(self):
        return self.product.name if self.product else None

    @property
    def difference(self):
        return None if self.counted_qty is None else self.counted_qty - self.system_qty


class ProductStock(TenantOwned, Base):
    """Quantity of one product in one warehouse. Product.quantity stays the total (kept in sync by app.stock)."""

    __tablename__ = "product_stock"
    __table_args__ = (CheckConstraint("quantity >= 0", name="ck_product_stock_quantity"),)

    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    warehouse_id = Column(Integer, ForeignKey("warehouses.id"), primary_key=True, index=True)
    quantity = Column(Numeric(12, 3), nullable=False, default=0, server_default="0")
    # حد الطلب الأدنى لهذا المخزن تحديدًا — يتجاوز reorder_level العام للمنتج عند ضبطه
    min_level = Column(Numeric(12, 3), nullable=True)
    # حد أقصى لكل مخزن (min-max): عند ضبطه يقود اقتراحات الشراء — الطلب حتى الامتلاء
    max_level = Column(Numeric(12, 3), nullable=True)

    warehouse = relationship("Warehouse")


class StockTransfer(TenantOwned, Base):
    """Goods moved between two warehouses. Created as 'pending', executed on approval."""

    __tablename__ = "stock_transfers"
    __table_args__ = (CheckConstraint("from_warehouse_id <> to_warehouse_id", name="ck_transfer_distinct_warehouses"),)

    id = Column(Integer, primary_key=True, index=True)
    from_warehouse_id = Column(Integer, ForeignKey("warehouses.id"), nullable=False, index=True)
    to_warehouse_id = Column(Integer, ForeignKey("warehouses.id"), nullable=False, index=True)
    notes = Column(Text, nullable=True)
    valuation = Column(String(10), nullable=False, server_default="cost")  # cost / sale
    # القيمة الدفترية المحجوزة في «مخزون تحت النقل» (1103) لحظة الاعتماد — أساس قيود الاستلام/الإلغاء
    booked_value = Column(Numeric(14, 2), nullable=True)
    status = Column(String(20), nullable=False, server_default="pending", index=True)  # pending/in_transit/completed/rejected/cancelled
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    username = Column(String(60), nullable=True)
    approved_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    rejection_reason = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    from_warehouse = relationship("Warehouse", foreign_keys=[from_warehouse_id])
    to_warehouse = relationship("Warehouse", foreign_keys=[to_warehouse_id])
    traces = relationship("TransferTrace", lazy="selectin")
    items = relationship("StockTransferItem", back_populates="transfer", cascade="all, delete-orphan", order_by="StockTransferItem.id")

    @property
    def from_warehouse_name(self):
        return self.from_warehouse.name if self.from_warehouse else None

    @property
    def to_warehouse_name(self):
        return self.to_warehouse.name if self.to_warehouse else None


class StockTransferItem(TenantOwned, Base):
    __tablename__ = "stock_transfer_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_transfer_item_quantity"),
        CheckConstraint("received_quantity + rejected_quantity <= quantity", name="ck_transfer_item_resolved_quantity"),
    )

    id = Column(Integer, primary_key=True, index=True)
    transfer_id = Column(Integer, ForeignKey("stock_transfers.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    quantity = Column(Numeric(12, 3), nullable=False)
    # ما وصل مخزن الهدف فعلًا (استلام جزئي متعدد) وما رُفض وأُعيد للمصدر
    received_quantity = Column(Numeric(12, 3), nullable=False, default=0, server_default="0")
    rejected_quantity = Column(Numeric(12, 3), nullable=False, default=0, server_default="0")

    transfer = relationship("StockTransfer", back_populates="items")
    product = relationship("Product")

    @property
    def sku(self):
        return self.product.sku if self.product else None

    @property
    def product_name(self):
        return self.product.name if self.product else None


class StockReservation(TenantOwned, Base):
    """حجز صريح لمسودة أمر بيع: يُخصم من «متاح للبيع» ويُحرَّر عند التأكيد/الإلغاء.

    ملاحظة التصميم: تأكيد أمر البيع يخصم المخزون فورًا في هذا النظام، لذا الحجز
    يخص مسودات البيع الموعودة للعميل قبل تأكيدها (ATP = الرصيد − الحجوزات)."""

    __tablename__ = "stock_reservations"
    __table_args__ = (UniqueConstraint("sales_order_id", "product_id", name="uq_reservation_order_product"),)

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    warehouse_id = Column(Integer, ForeignKey("warehouses.id", ondelete="CASCADE"), nullable=False, index=True)
    sales_order_id = Column(Integer, ForeignKey("sales_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    quantity = Column(Numeric(12, 3), nullable=False)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    product = relationship("Product")
    warehouse = relationship("Warehouse")
    sales_order = relationship("SalesOrder")


class ProductSerial(TenantOwned, Base):
    """رقم تسلسلي لصنف متتبع: يُسجل عند الاستلام ويُربط بالبيع — حالته (متاح/مباع)."""

    __tablename__ = "product_serials"
    __table_args__ = (UniqueConstraint("company_id", "product_id", "serial", name="uq_serial_per_product"),)

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    warehouse_id = Column(Integer, ForeignKey("warehouses.id", ondelete="CASCADE"), nullable=False, index=True)
    serial = Column(String(80), nullable=False)
    status = Column(String(20), nullable=False, server_default="in_stock", index=True)  # in_stock | sold
    source_ref = Column(String(80), nullable=True)  # PO-x / يدوي
    sale_ref = Column(String(80), nullable=True)  # SO-x
    received_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    sold_at = Column(DateTime(timezone=True), nullable=True)

    product = relationship("Product")
    warehouse = relationship("Warehouse")

    @property
    def warehouse_name(self):
        return self.warehouse.name if self.warehouse else None

    @property
    def warranty_end(self):
        """نهاية الضمان = تاريخ الاستلام + مدة الضمان بالشهور (إن ضُبطت)."""
        if self.received_at is None or self.product is None or self.product.warranty_months is None:
            return None
        months = int(self.product.warranty_months)
        received = self.received_at if self.received_at.tzinfo is None else self.received_at.replace(tzinfo=None)
        y, m = received.year, received.month + months
        y += (m - 1) // 12
        m = (m - 1) % 12 + 1
        day = min(received.day, [31, 29 if y % 4 == 0 and (y % 100 != 0 or y % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1])
        return received.replace(year=y, month=m, day=day).date()


class TransferTrace(TenantOwned, Base):
    """Transfer-specific custody, independent of other shipments in shared transit."""
    __tablename__ = "transfer_traces"
    __table_args__ = (UniqueConstraint("transfer_id", "product_id", name="uq_transfer_trace"),)
    id = Column(Integer, primary_key=True)
    transfer_id = Column(Integer, ForeignKey("stock_transfers.id", ondelete="RESTRICT"), nullable=False)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    allocations = Column(JSON, nullable=False)
