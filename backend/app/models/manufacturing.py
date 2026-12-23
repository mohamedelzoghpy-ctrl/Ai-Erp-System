"""Manufacturing models: BOMs, work centers, production orders, batches, QC templates and subcontract custody."""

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


class Bom(TenantOwned, Base):
    """قائمة مواد التصنيع (BOM): مكونات إنتاج `output_qty` وحدة من المنتج النهائي."""

    __tablename__ = "boms"
    __table_args__ = (UniqueConstraint("company_id", "product_id", "version", name="uq_bom_product_version"),)

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)  # المنتج النهائي
    version = Column(String(20), nullable=False, default="v1", server_default="v1")
    output_qty = Column(Integer, nullable=False, default=1, server_default="1")  # الكمية الناتجة من هذه القائمة
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    # سريان الإصدار (اختياري): تُختار القائمة المفعّلة التي يشمل تاريخ الأمر فترتها — NULL = دائمة
    valid_from = Column(Date, nullable=True)
    valid_to = Column(Date, nullable=True)
    notes = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    product = relationship("Product")
    items = relationship("BomItem", back_populates="bom", cascade="all, delete-orphan")
    operations = relationship("BomOperation", back_populates="bom", cascade="all, delete-orphan", order_by="BomOperation.seq")


class WorkCenter(TenantOwned, Base):
    """مركز تشغيل (قسم/ماكينة) — وحدة الموارد التي تُنفذ عليها عمليات التشغيل."""

    __tablename__ = "work_centers"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_work_center_company_name"),)

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    capacity_per_hour = Column(Numeric(12, 3), nullable=True)  # الوحدات القابلة للتنفيذ بالساعة
    hourly_cost = Column(Numeric(14, 2), nullable=True)  # تكلفة ساعة التشغيل (أجور + أعباء)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    notes = Column(String(200), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BomOperation(TenantOwned, Base):
    """عملية (مرحلة تشغيل) ضمن مسار تصنيع قائمة المواد — مرتبة بالتسلسل seq."""

    __tablename__ = "bom_operations"
    __table_args__ = (UniqueConstraint("bom_id", "seq", name="uq_bom_operation_seq"),)

    id = Column(Integer, primary_key=True, index=True)
    bom_id = Column(Integer, ForeignKey("boms.id", ondelete="CASCADE"), nullable=False, index=True)
    seq = Column(Integer, nullable=False)  # ترتيب المرحلة (1، 2، …)
    name = Column(String(150), nullable=False)  # اسم المرحلة (قص / تجميع / صباغة …)
    work_center_id = Column(Integer, ForeignKey("work_centers.id"), nullable=True, index=True)
    run_minutes_per_unit = Column(Numeric(10, 3), nullable=False, default=0, server_default="0")  # دقائق التشغيل للوحدة
    notes = Column(String(200), nullable=True)

    bom = relationship("Bom", back_populates="operations")
    work_center = relationship("WorkCenter")


class BomItem(TenantOwned, Base):
    """مكوّن في قائمة المواد: كمية لكل وحدة ناتجة + نسبة فاقد، ويُصرف اختياريًا في مرحلة محددة."""

    __tablename__ = "bom_items"
    __table_args__ = (UniqueConstraint("bom_id", "component_id", name="uq_bom_component"),)

    id = Column(Integer, primary_key=True, index=True)
    bom_id = Column(Integer, ForeignKey("boms.id", ondelete="CASCADE"), nullable=False, index=True)
    component_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)  # المكوّن (خامة)
    qty_per_output = Column(Numeric(12, 3), nullable=False)  # كمية المكوّن لكل وحدة ناتجة (تسمح بكسور مثل 0.5 كجم)
    scrap_pct = Column(Numeric(5, 2), nullable=False, default=0, server_default="0")  # نسبة الفاقد %
    # الخامة البديلة عند نقص الأساسية (تُصرف بنفس الكمية عند توفرها)
    substitute_product_id = Column(Integer, ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    operation_seq = Column(Integer, nullable=True)  # مرحلة الصرف (NULL = الصرف المجمّع التقليدي)
    notes = Column(String(200), nullable=True)

    bom = relationship("Bom", back_populates="items")
    component = relationship("Product", foreign_keys=[component_id])
    substitute_product = relationship("Product", foreign_keys=[substitute_product_id])


class ProductionOrder(TenantOwned, Base):
    """أمر تصنيع: صرف خامات حسب قائمة المواد وتشغيل دفعات المنتج النهائي.

    Lifecycle: draft -> in_progress (issue: صرف خامات + قيد WIP) -> completed (produce batches / close with variance) | cancelled (draft only).
    """

    __tablename__ = "production_orders"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_production_order_company_code"),)

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(50), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)  # المنتج النهائي
    bom_id = Column(Integer, ForeignKey("boms.id"), nullable=True, index=True)  # القائمة المستخدمة
    qty_planned = Column(Numeric(12, 3), nullable=False)
    qty_produced = Column(Numeric(12, 3), nullable=False, default=0, server_default="0")
    qty_scrapped = Column(Numeric(12, 3), nullable=False, default=0, server_default="0")
    scrap_cost = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")  # إجمالي تكلفة الهالك المُرحّلة من WIP (أمر + مراحل)
    std_unit_cost = Column(Numeric(14, 4), nullable=True)  # التكلفة القياسية للوحدة وقت الإنشاء (من قائمة المواد)
    parent_order_id = Column(Integer, ForeignKey("production_orders.id"), nullable=True, index=True)  # أمر فرعي من تصنيع مرحلي
    # تصنيع حسب الطلب: أمر البيع الذي دفع هذا الأمر (MRP التنفيذي)
    sales_order_id = Column(Integer, ForeignKey("sales_orders.id", ondelete="SET NULL"), nullable=True, index=True)
    production_line_id = Column(Integer, ForeignKey("production_lines.id"), nullable=True)  # خط الإنتاج
    status = Column(String(20), nullable=False, default="draft", server_default="draft", index=True)  # draft | in_progress | completed | cancelled
    raw_warehouse_id = Column(Integer, ForeignKey("warehouses.id"), nullable=False)  # مخزن الخامات
    output_warehouse_id = Column(Integer, ForeignKey("warehouses.id"), nullable=False)  # مخزن المنتج التام
    subcontractor_id = Column(Integer, ForeignKey("suppliers.id"), nullable=True, index=True)  # مورد التصنيع الخارجي
    scheduled_date = Column(Date, nullable=True)
    shift_plan = Column(JSON(none_as_null=True), nullable=True)
    notes = Column(Text, nullable=True)
    # مركز التكلفة: يُختم على كل قيود الأمر (صرف/إنتاج/سكراب/فروق) للتحليل المحاسبي
    cost_center_id = Column(Integer, ForeignKey("cost_centers.id", ondelete="SET NULL"), nullable=True)
    # أولوية الجدولة: 1 أعلى · 5 افتراضي · 9 أدنى — تُرتب بها قوائم التشغيل والجدولة
    priority = Column(Integer, nullable=False, default=5, server_default="5")
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    product = relationship("Product")
    bom = relationship("Bom")
    raw_warehouse = relationship("Warehouse", foreign_keys=[raw_warehouse_id])
    output_warehouse = relationship("Warehouse", foreign_keys=[output_warehouse_id])
    subcontractor = relationship("Supplier")
    consumptions = relationship("ProductionConsumption", back_populates="order", cascade="all, delete-orphan")
    costs = relationship("ProductionCost", back_populates="order", cascade="all, delete-orphan")
    byproducts_rel = relationship("ProductionByProduct", back_populates="order")
    batches = relationship("ProductionBatch", back_populates="order", cascade="all, delete-orphan")
    production_line = relationship("ProductionLine")
    item_snapshots = relationship("ProductionOrderItem", back_populates="order", cascade="all, delete-orphan")
    operations = relationship("ProductionOrderOperation", back_populates="order", cascade="all, delete-orphan", order_by="ProductionOrderOperation.seq")

    @property
    def costs_total(self) -> Decimal:
        return sum((Decimal(c.amount or 0) for c in self.costs), Decimal("0"))


class ProductionOrderOperation(TenantOwned, Base):
    """نسخة المرحلة على أمر التشغيل (snapshot من مسار قائمة المواد) — تتبّع الصرف والإنتاج المرحلي."""

    __tablename__ = "production_order_operations"
    __table_args__ = (UniqueConstraint("order_id", "seq", name="uq_poo_order_seq"),)

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("production_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    seq = Column(Integer, nullable=False)
    name = Column(String(150), nullable=False)
    work_center_id = Column(Integer, ForeignKey("work_centers.id"), nullable=True, index=True)
    run_minutes_per_unit = Column(Numeric(10, 3), nullable=False, default=0, server_default="0")
    status = Column(String(20), nullable=False, default="pending", server_default="pending")  # pending | in_progress | done
    qty_done = Column(Numeric(12, 3), nullable=False, default=0, server_default="0")
    qty_scrapped = Column(Numeric(12, 3), nullable=False, default=0, server_default="0")
    issued = Column(Boolean, nullable=False, default=False, server_default="false")  # هل صُرفت خامات هذه المرحلة؟
    completed_at = Column(DateTime(timezone=True), nullable=True)
    # مشغّل العملية (اسم حر — بدون ربط HR) + لحظة أول تقدم
    operator_name = Column(String(100), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)

    order = relationship("ProductionOrder", back_populates="operations")
    work_center = relationship("WorkCenter")


class ProductionOrderItem(TenantOwned, Base):
    """نسخة بنود قائمة المواد على أمر التشغيل (snapshot عند الإنشاء) — تعديل القائمة لاحقًا لا يغيّر الأوامر القديمة."""

    __tablename__ = "production_order_items"
    __table_args__ = (UniqueConstraint("order_id", "component_id", name="uq_poi_order_component"),)

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("production_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    component_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    qty_per_output = Column(Numeric(12, 3), nullable=False)
    scrap_pct = Column(Numeric(5, 2), nullable=False, default=0, server_default="0")
    # التكلفة القياسية للوحدة المكوّنة وقت إنشاء الأمر — أساس تفكيك انحرافات (سعر/استخدام)
    std_cost = Column(Numeric(14, 4), nullable=True)  # NULL = أوامر قديمة قبل التدقيق
    operation_seq = Column(Integer, nullable=True)
    notes = Column(String(200), nullable=True)

    order = relationship("ProductionOrder", back_populates="item_snapshots")
    component = relationship("Product")


class ProductionCost(TenantOwned, Base):
    """أجور تشغيل وأعباء غير مباشرة مضافة على أمر التصنيع (تُحمّل على WIP)."""

    __tablename__ = "production_costs"

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("production_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    cost_type = Column(String(20), nullable=False, index=True)  # labor | overhead
    amount = Column(Numeric(14, 2), nullable=False)
    description = Column(String(200), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    order = relationship("ProductionOrder", back_populates="costs")


class ProductionBatch(TenantOwned, Base):
    """دفعة إنتاج من أمر تصنيع — لحظة تتبع وفحص الجودة."""

    __tablename__ = "production_batches"
    __table_args__ = (UniqueConstraint("order_id", "batch_no", name="uq_production_batch_no"),)

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("production_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    batch_no = Column(String(50), nullable=False)
    qty = Column(Numeric(12, 3), nullable=False)
    cost = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")  # التكلفة المخصصة للدفعة
    qc_status = Column(String(20), nullable=False, default="pending", server_default="pending", index=True)  # pending | passed | rejected
    # محاولة الفحص الحالية (إعادة الفحص تزيدها) — قياسات كل محاولة تُحفظ في batch_qc_results
    qc_attempt = Column(Integer, nullable=False, default=1, server_default="1")
    # مشغّل الدفعة (من شاشة الطابق)
    operator_name = Column(String(100), nullable=True)
    produced_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    notes = Column(String(200), nullable=True)

    order = relationship("ProductionOrder", back_populates="batches")


class ProductionLine(TenantOwned, Base):
    """خطوط/ورش الإنتاج: سعة و تكلفة تشغيل بالساعة."""

    __tablename__ = "production_lines"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_production_line_company_name"),)

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    capacity_per_hour = Column(Integer, nullable=True)  # الوحدات المنتجة بالساعة
    hourly_cost = Column(Numeric(14, 2), nullable=True)  # تكلفة تشغيل الساعة
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class QcTemplate(TenantOwned, Base):
    """نموذج فحص جودة: قائمة معايير تُقاس على دفعات الإنتاج."""

    __tablename__ = "qc_templates"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_qc_template_name"),)

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    description = Column(String(255), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    parameters = relationship("QcParameter", back_populates="template", cascade="all, delete-orphan")


class QcParameter(TenantOwned, Base):
    """معيار قياس: رقمي بنطاق (حد أدنى/أعلى) أو مطابقة منطقية."""

    __tablename__ = "qc_parameters"
    __table_args__ = (UniqueConstraint("template_id", "name", name="uq_qc_parameter_name"),)

    id = Column(Integer, primary_key=True, index=True)
    template_id = Column(Integer, ForeignKey("qc_templates.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(150), nullable=False)
    unit = Column(String(30), nullable=True)
    param_type = Column(String(10), nullable=False, default="number", server_default="number")  # number | bool
    min_value = Column(Numeric(12, 3), nullable=True)
    max_value = Column(Numeric(12, 3), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    template = relationship("QcTemplate", back_populates="parameters")


class QcProductRequirement(TenantOwned, Base):
    """ربط نموذج فحص بمنتج: الفحوصات المطلوبة قبل اعتماد دفعاته."""

    __tablename__ = "qc_product_requirements"
    __table_args__ = (UniqueConstraint("company_id", "product_id", "template_id", name="uq_qc_product_template"),)

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    template_id = Column(Integer, ForeignKey("qc_templates.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    product = relationship("Product")
    template = relationship("QcTemplate")


class BatchQcResult(TenantOwned, Base):
    """نتائج قياس معايير الجودة لدفعة إنتاج — قيم مسجلة + حكم مطابقة لكل معيار."""

    __tablename__ = "batch_qc_results"
    __table_args__ = (UniqueConstraint("batch_id", "attempt", "parameter_id", name="uq_batch_qc_result_attempt"),)

    id = Column(Integer, primary_key=True, index=True)
    batch_id = Column(Integer, ForeignKey("production_batches.id", ondelete="CASCADE"), nullable=False, index=True)
    # محاولة الفحص (1 = الأولى) — إعادة الفحص تنشئ محاولة جديدة بقياسات نظيفة
    attempt = Column(Integer, nullable=False, default=1, server_default="1")
    parameter_id = Column(Integer, ForeignKey("qc_parameters.id", ondelete="SET NULL"), nullable=True, index=True)
    template_id = Column(Integer, ForeignKey("qc_templates.id", ondelete="SET NULL"), nullable=True, index=True)
    parameter_name = Column(String(150), nullable=False)  # snapshot — يبقى بعد تعديل/حذف النموذج
    unit = Column(String(30), nullable=True)
    value_num = Column(Numeric(12, 3), nullable=True)
    value_text = Column(String(200), nullable=True)
    pass_fail = Column(Boolean, nullable=True)
    recorded_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    batch = relationship("ProductionBatch")
    parameter = relationship("QcParameter")


class ProductionConsumption(TenantOwned, Base):
    """الخامات المستهلكة فعليًا عند بدء التشغيل (snapshot بتكلفة لحظة الصرف)."""

    __tablename__ = "production_consumptions"
    __table_args__ = (UniqueConstraint("order_id", "component_id", name="uq_production_consumption"),)

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("production_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    component_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    qty = Column(Numeric(12, 3), nullable=False)
    unit_cost = Column(Numeric(12, 2), nullable=False, default=0, server_default="0")  # تكلفة الوحدة وقت الصرف

    order = relationship("ProductionOrder", back_populates="consumptions")
    component = relationship("Product")

    @property
    def total_cost(self) -> Decimal:
        return (Decimal(self.qty or 0) * Decimal(self.unit_cost or 0)).quantize(Decimal("0.01"))


class SubcontractCustody(TenantOwned, Base):
    """عهدة خامات لدى مُصنّع خارجي: ما سُلّم له فيزيائيًا وما أُرجع — تتبع فوق مسار WIP القائم.

    الصرف المحاسبي يبقى عبر issue (Dr WIP/Cr مخزون) — العهدة سجل موقع فيزيائي فقط."""

    __tablename__ = "subcontract_custodies"
    __table_args__ = (UniqueConstraint("order_id", "product_id", name="uq_subcontract_custody"),)

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("production_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    subcontractor_id = Column(Integer, ForeignKey("suppliers.id", ondelete="SET NULL"), nullable=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    qty_sent = Column(Numeric(12, 3), nullable=False, default=0, server_default="0")
    qty_returned = Column(Numeric(12, 3), nullable=False, default=0, server_default="0")
    notes = Column(String(200), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    order = relationship("ProductionOrder")
    product = relationship("Product")
    subcontractor = relationship("Supplier")


class ProductionDowntime(TenantOwned, Base):
    """توقف خط إنتاج: السبب والمدة — يدخل في مؤشر التوافر (OEE مبسط)."""

    __tablename__ = "production_downtimes"

    id = Column(Integer, primary_key=True, index=True)
    line_id = Column(Integer, ForeignKey("production_lines.id", ondelete="CASCADE"), nullable=False, index=True)
    started_at = Column(DateTime(timezone=True), nullable=False)
    ended_at = Column(DateTime(timezone=True), nullable=True)   # NULL = التوقف مستمر
    minutes = Column(Integer, nullable=True)                     # يُحسب تلقائياً عند الإغلاق أو يُدخل يدوياً
    reason = Column(String(100), nullable=False)                 # عطل / صيانة / نقص خامات / غيره
    notes = Column(String(200), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    line = relationship("ProductionLine")
