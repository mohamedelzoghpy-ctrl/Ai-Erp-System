"""Manufacturing schemas: BOMs, work centers, production lines and orders, batches, QC, costs and variances, MRP, subcontracting, downtime/OEE, lot tracing."""

from datetime import date, datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from .common import ORMModel

class MrpTransfer(BaseModel):
    warehouse_id: int
    warehouse_name: str
    quantity: float


class MrpRow(BaseModel):
    local_shortage: float = 0
    warehouse_id: Optional[int] = None
    warehouse_name: Optional[str] = None
    company_stock: float = 0
    incoming: float = 0
    draft_purchases: float = 0
    incoming_used: float = 0
    transfers: List[MrpTransfer] = Field(default_factory=list)
    product_id: int
    sku: str
    name: str
    level: int  # 0 = طلب مباشر · 1+ = مكونات مفجّرة من قوائم المواد
    gross: float
    on_hand: float
    net: float
    action: str  # produce | purchase | none
    suggested_qty: float
    supplier_id: Optional[int] = None
    supplier_name: Optional[str] = None
    bom_id: Optional[int] = None


class MrpSummary(BaseModel):
    direct_shortages: int
    component_shortages: int
    produce_count: int
    purchase_count: int


class MrpTimeBucketRow(BaseModel):
    """صف MRP زمني: صافي الاحتياج مربوط بتاريخ — order_by = need_by − lead_time."""
    product_id: int
    sku: str
    name: str
    level: int
    action: str  # produce | purchase | none
    gross: float
    on_hand: float
    net: float
    suggested_qty: float  # بعد أرضية min_order_qty
    need_by: date  # تاريخ الحاجة (تسليم أمر البيع أو اليوم)
    order_by: date  # تاريخ بدء التوريد/الإنتاج (need_by − lead_time_days)
    week_start: date  # بداية أسبوع الجدولة (الاثنين)
    lead_time_days: int
    supplier_id: Optional[int] = None
    supplier_name: Optional[str] = None
    bom_id: Optional[int] = None


class MrpTimePhasedReport(BaseModel):
    generated_at: datetime
    rows: List[MrpTimeBucketRow]
    summary: MrpSummary


class MrpReport(BaseModel):
    generated_at: datetime
    include_safety: bool
    demand_basis: str = "confirmed"  # أساس الطلب المعلن: confirmed (مؤكدة غير مسلّمة) / draft / all
    summary: MrpSummary
    rows: List[MrpRow]


class BomOperationIn(BaseModel):
    seq: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=150)
    work_center_id: Optional[int] = None
    run_minutes_per_unit: float = Field(default=0, ge=0)
    notes: Optional[str] = Field(default=None, max_length=200)


class BomOperationOut(ORMModel):
    id: int
    seq: int
    name: str
    work_center_id: Optional[int] = None
    work_center_name: Optional[str] = None
    run_minutes_per_unit: float
    notes: Optional[str] = None


class BomItemIn(BaseModel):
    component_id: int
    qty_per_output: Decimal = Field(gt=0, max_digits=12, decimal_places=3)  # كمية المكوّن لكل وحدة ناتجة
    scrap_pct: Decimal = Field(default=Decimal("0"), ge=0, le=100, max_digits=5, decimal_places=2)
    operation_seq: Optional[int] = None  # مرحلة الصرف (NULL = الصرف المجمّع عند بدء التشغيل)
    notes: Optional[str] = Field(default=None, max_length=200)
    substitute_product_id: Optional[int] = None


class BomCreate(BaseModel):
    product_id: int
    version: str = Field(default="v1", max_length=20)
    output_qty: float = Field(default=1, ge=1)  # الكمية الناتجة من القائمة
    is_active: bool = True
    valid_from: Optional[date] = None  # سريان الإصدار — NULL = دائمة
    valid_to: Optional[date] = None
    notes: Optional[str] = None
    items: List[BomItemIn] = []
    operations: List[BomOperationIn] = []  # مسار التشغيل (مراحل مرتبة)


class BomItemOut(ORMModel):
    id: int
    component_id: int
    substitute_product_id: Optional[int] = None
    component_name: Optional[str] = None
    component_code: Optional[str] = None
    component_unit: Optional[str] = None
    qty_per_output: Decimal
    scrap_pct: Decimal
    operation_seq: Optional[int] = None
    notes: Optional[str] = None


class BomOut(ORMModel):
    id: int
    product_id: int
    product_name: Optional[str] = None
    version: str
    output_qty: float
    is_active: bool
    valid_from: Optional[date] = None
    valid_to: Optional[date] = None
    notes: Optional[str] = None
    items: List[BomItemOut] = []
    operations: List[BomOperationOut] = []
    created_at: datetime


class ProductionOrderCreate(BaseModel):
    product_id: int
    bom_id: Optional[int] = None  # auto-picks the active BOM when omitted
    qty_planned: float = Field(ge=1)
    raw_warehouse_id: int
    output_warehouse_id: int
    subcontractor_id: Optional[int] = None  # مورد التصنيع الخارجي (اختياري)
    production_line_id: Optional[int] = None  # خط الإنتاج
    sales_order_id: Optional[int] = None  # تصنيع حسب الطلب — أمر البيع المربوط
    cost_center_id: Optional[int] = None  # مركز التكلفة: يُختم على كل قيود الأمر
    priority: int = Field(default=5, ge=1, le=9)  # أولوية الجدولة: 1 أعلى
    scheduled_date: Optional[date] = None
    notes: Optional[str] = None


class ProductionVarianceLine(BaseModel):
    """سطر انحرافات مكوّن: الاستخدام (كمية) والسعر (تكلفة) — مجموعهما = فعلي − قياسي."""
    component_id: int
    sku: Optional[str] = None
    name: Optional[str] = None
    std_qty: Decimal  # الكمية القياسية للكمية المنتجة فعلاً
    actual_qty: Decimal
    std_unit_cost: Decimal
    actual_unit_cost: Decimal
    usage_variance: Decimal  # (فعلي − قياسي) × القياسي — موجب = استهلاك زائد
    price_variance: Decimal  # فعلي × (الفعلي − القياسي) — موجب = تكلفة أعلى
    total_variance: Decimal
    planned_in_bom: bool = True


class ProductionVariancesOut(BaseModel):
    order_id: int
    code: str
    status: str
    produced_qty: Decimal
    std_unit_cost: Optional[Decimal] = None
    lines: List[ProductionVarianceLine]
    unplanned_value: Decimal  # استهلاك لمكونات خارج قائمة الأمر (بدائل/تسويات)
    costs_spend: Decimal  # أجور/أعباء/خارجي مضافة (لا معيارية لها في v1)
    std_total: Decimal
    actual_total: Decimal
    total_variance: Decimal


class ProductionMaterialReturnIn(BaseModel):
    """إرجاع مواد جزئي من أمر قيد التنفيذ إلى مخزن الخامات (Dr 1101 / Cr WIP)."""
    component_id: int
    qty: float = Field(ge=1)
    reason: Optional[str] = Field(default=None, max_length=200)


class ProductionFgReturnIn(BaseModel):
    """مرتجع تامة الصنع: كمية منتجة تعود WIP لإعادة الشغل (Dr WIP / Cr المخزون)."""
    qty: float = Field(ge=1)
    reason: Optional[str] = Field(default=None, max_length=200)
    batch_no: Optional[str] = Field(default=None, max_length=60, description="الدفعة المرجع منها — الافتراضي آخر دفعة")


class ProductionConsumptionOut(ORMModel):
    component_id: int
    component_name: Optional[str] = None
    component_unit: Optional[str] = None
    qty: float
    unit_cost: Decimal
    total_cost: Decimal


class ProductionCostIn(BaseModel):
    cost_type: Literal["labor", "overhead", "subcontract"]
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    description: Optional[str] = Field(default=None, max_length=200)


class ProductionCostOut(ORMModel):
    id: int
    cost_type: Literal["labor", "overhead", "subcontract"]
    amount: Decimal
    description: Optional[str] = None
    created_at: datetime


class ByProductOut(ORMModel):
    id: int
    order_id: int
    batch_id: Optional[int] = None
    product_id: int
    product_name: Optional[str] = None
    qty: Decimal
    unit_value: Decimal


class ProductionOrderOut(ORMModel):
    shift_plan: Optional[List[dict]] = None
    id: int
    code: str
    product_id: int
    product_name: Optional[str] = None
    bom_id: Optional[int] = None
    qty_planned: float
    qty_produced: float
    status: str
    priority: int = 5
    raw_warehouse_id: int
    raw_warehouse_name: Optional[str] = None
    output_warehouse_id: int
    output_warehouse_name: Optional[str] = None
    subcontractor_id: Optional[int] = None
    subcontractor_name: Optional[str] = None
    estimated_minutes: Optional[float] = None  # دقائق التشغيل المقدرة (مراحل الأمر × الكمية المخططة)
    materials_available: Optional[bool] = None  # توفر الخامات بالكامل في مخزن الخامات (للأوامر النشطة)
    production_line_id: Optional[int] = None
    production_line_name: Optional[str] = None
    scheduled_date: Optional[date] = None
    is_late: Optional[bool] = None
    qty_scrapped: float = 0
    scrap_cost: Decimal = Decimal("0")
    std_unit_cost: Optional[Decimal] = None
    parent_order_id: Optional[int] = None
    notes: Optional[str] = None
    sales_order_id: Optional[int] = None
    byproducts: List[ByProductOut] = []
    consumptions: List[ProductionConsumptionOut] = []
    costs: List[ProductionCostOut] = []
    costs_total: Decimal = Decimal("0")
    batches: List["ProductionBatchOut"] = []
    children: List["ProductionChildOut"] = []
    operations: List["ProductionOrderOperationOut"] = []
    created_at: datetime


class ProductionBatchOut(ORMModel):
    id: int
    batch_no: str
    qty: float
    cost: Decimal
    qc_status: Literal["pending", "passed", "rejected"]
    qc_attempt: int = 1
    operator_name: Optional[str] = None
    produced_at: datetime
    notes: Optional[str] = None


class ProductionChildOut(ORMModel):
    id: int
    code: str
    product_id: int
    product_name: Optional[str] = None
    qty_planned: float
    status: str


class ProductionOrderOperationOut(ORMModel):
    id: int
    seq: int
    name: str
    work_center_id: Optional[int] = None
    work_center_name: Optional[str] = None
    run_minutes_per_unit: float
    status: Literal["pending", "in_progress", "done"]
    qty_done: float
    qty_scrapped: float
    issued: bool
    completed_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    operator_name: Optional[str] = None


class BatchQcIn(BaseModel):
    result: Literal["passed", "rejected"]
    notes: Optional[str] = Field(default=None, max_length=200)  # سبب الرفض (إلزامي عند الرفض)


class OperationProgressIn(BaseModel):
    qty_done: float = Field(ge=1)  # الكمية المكتملة في هذه المرحلة
    qty_scrapped: float = Field(default=0, ge=0)
    operator_name: Optional[str] = Field(default=None, max_length=100)


class WorkCenterIn(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    capacity_per_hour: Optional[float] = Field(default=None, gt=0)
    hourly_cost: Optional[Decimal] = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    notes: Optional[str] = Field(default=None, max_length=200)


class WorkCenterOut(ORMModel):
    id: int
    name: str
    capacity_per_hour: Optional[float] = None
    hourly_cost: Optional[Decimal] = None
    notes: Optional[str] = None
    is_active: bool
    created_at: datetime


class ProductionLineIn(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    capacity_per_hour: Optional[float] = Field(default=None, gt=0)
    hourly_cost: Optional[Decimal] = Field(default=None, ge=0, max_digits=14, decimal_places=2)


class ProductionLineOut(ORMModel):
    id: int
    name: str
    capacity_per_hour: Optional[float] = None
    hourly_cost: Optional[Decimal] = None
    is_active: bool
    created_at: datetime


class ManufacturingReportLine(BaseModel):
    order_id: int
    code: str
    product_name: Optional[str] = None
    qty_planned: float
    qty_produced: float
    materials: Decimal
    costs: Decimal
    total: Decimal
    unit_cost: Decimal
    variance: Decimal
    std_unit_cost: Optional[Decimal] = None   # التكلفة القياسية للوحدة وقت إنشاء الأمر
    std_total: Optional[Decimal] = None       # القياسية × المنتج فعليًا
    variance_std: Optional[Decimal] = None    # الفعلي − القياسي (تحليل الربح والخسارة)


class ManufacturingByProduct(BaseModel):
    product_id: int
    product_name: Optional[str] = None
    orders: int
    qty_produced: float
    total: Decimal


class ManufacturingReportOut(BaseModel):
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    lines: List[ManufacturingReportLine]
    total_orders: int
    total_qty_produced: float
    total_materials: Decimal
    total_costs: Decimal
    total: Decimal
    total_variance: Decimal
    total_variance_std: Decimal = Decimal("0")  # إجمالي (الفعلي − القياسي)
    by_product: List[ManufacturingByProduct]


class ByProductIn(BaseModel):
    product_id: int
    qty: float = Field(ge=1)


class ProductionProduceIn(BaseModel):
    qty: float = Field(ge=1)  # كمية الدفعة المنتجة
    operator_name: Optional[str] = Field(default=None, max_length=100)  # مشغّل الدفعة (شاشة الطابق)
    byproducts: List[ByProductIn] = []  # منتجات ثانوية تُضاف للمخزن وتخفّض WIP بقيمتها


class BomCopyIn(BaseModel):
    version: Optional[str] = Field(default=None, max_length=20)  # فارغ = اقتراح vN التالي تلقائيًا
    is_active: bool = False  # فعّل النسخة الجديدة فورًا؟


class ProductionScheduleIn(BaseModel):
    scheduled_date: Optional[date] = None  # تاريخ التشغيل المخطط — NULL = إزالة الجدولة
    production_line_id: Optional[int] = None  # خط الإنتاج — NULL = بدون خط


class ConsumptionLotRow(BaseModel):
    component_id: int
    component_name: str
    lot_id: int
    lot_code: str
    qty: float
    source: str
    reference: Optional[str] = None
    expiry_date: Optional[date] = None


class WorkCenterPerfRow(BaseModel):
    work_center_id: int
    name: str
    orders_count: int = 0
    qty_done: float = 0
    qty_scrapped: float = 0
    actual_minutes: float = 0
    planned_minutes: float = 0
    utilization: float = 0  # الفعلي ÷ المخطط %


class WorkCenterLoad(BaseModel):
    work_center_id: int
    name: str
    day: Optional[date]
    order_codes: List[str]
    remaining_minutes: float
    unknown_durations: int
    active: bool


class WorkCenterPerfOut(BaseModel):
    loads: List[WorkCenterLoad] = []
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    rows: List[WorkCenterPerfRow] = []


class ProductionScrapIn(BaseModel):
    qty: float = Field(ge=1)  # كمية الهالك
    notes: Optional[str] = Field(default=None, max_length=200)


class WipOrderOut(BaseModel):
    id: int
    code: str
    product_id: int
    product_name: Optional[str] = None
    qty_planned: float
    qty_produced: float
    remaining: float
    materials: Decimal
    costs: Decimal
    wip_value: Decimal
    unit_cost: Decimal
    scheduled_date: Optional[date] = None


class MaterialsAvailabilityItem(BaseModel):
    component_id: int
    component_name: Optional[str] = None
    component_unit: Optional[str] = None
    required: Decimal          # المطلوب حسب القائمة (بالخامات المرحلية أيضًا)
    available: Decimal         # المتاح في مخزن الخامات الآن
    unit_cost: Decimal
    enough: bool
    staged: bool = False       # مرتبطة بمرحلة (تُصرف من الصرف المرحلي)


class MaterialsAvailabilityOut(BaseModel):
    order_id: int
    code: str
    warehouse_name: Optional[str] = None
    lines: List[MaterialsAvailabilityItem]
    all_available: bool
    missing_count: int


class MrpComponentSuggestion(BaseModel):
    product_id: int
    product_name: Optional[str] = None
    unit: Optional[str] = None
    required_total: Decimal    # إجمالي المطلوب عبر كل المستويات
    in_stock: Decimal          # الرصيد الكلي بكل المخازن
    shortfall: Decimal         # العجز (موجب) أو الفائض (0)
    has_bom: bool              # يُنتج داخليًا (أمر تصنيع) أم يُشترى
    suggested_qty: Decimal     # الكمية المقترح إنتاجها أو شراؤها


class MrpSuggestionOut(BaseModel):
    product_id: int
    product_name: Optional[str] = None
    qty: Decimal
    lines: List[MrpComponentSuggestion]


class MrpAggregateOut(BaseModel):
    """تخطيط الاحتياجات الإجمالي: لكل منتج مصنّع — المطلوب مقابل الرصيد واقتراح الكمية.
    أساس الطلب معلن في demand_basis: draft (مسودات — المؤكدة خُصم مخزونها) / confirmed (مؤكدة غير مسلّمة) / all."""
    demand_basis: str = "draft"
    lines: List["MrpAggregateRow"]


class MrpAggregateRow(BaseModel):
    product_id: int
    product_name: Optional[str] = None
    unit: Optional[str] = None
    in_stock: Decimal            # الرصيد الكلي بكل المخازن
    open_demand: Decimal         # كمية الطلب المفتوح حسب demand_basis المعلن
    shortfall: Decimal           # ما يجب إنتاجه لسد الطلب المفتوح (عند العجز)
    has_bom: bool


class MrpExecuteItem(BaseModel):
    product_id: int
    qty: float = Field(ge=1)
    action: Literal["produce", "buy"]
    supplier_id: Optional[int] = None       # مطلوب للشراء
    purchase_price: Optional[Decimal] = Field(default=None, ge=0)  # اختيارية للشراء — الافتراضي سعر التكلفة
    scheduled_date: Optional[date] = None


class MrpExecuteIn(BaseModel):
    raw_warehouse_id: int                    # مخزن صرف الخامات لأوامر الإنتاج
    output_warehouse_id: int                 # مخزن استلام الناتج
    purchase_warehouse_id: Optional[int] = None  # مخزن استلام الشراء (يُدمج من raw إن غاب)
    items: List[MrpExecuteItem] = Field(min_length=1)


class MrpExecuteResult(BaseModel):
    product_id: int
    action: str
    ok: bool
    order_id: Optional[int] = None
    order_code: Optional[str] = None
    reason: Optional[str] = None


class MrpExecuteOut(BaseModel):
    created: List[MrpExecuteResult] = []
    skipped: List[MrpExecuteResult] = []


class BomCostRollupLine(BaseModel):
    component_id: int
    component_name: Optional[str] = None
    qty_per_output: Decimal
    scrap_pct: Decimal
    source: str                       # own_bom | cost_price
    unit_cost: Decimal                # تكلفة الوحدة من مصدرها
    line_cost: Decimal                # الكمية × التكلفة (بالهالك)


class BomCostRollupOut(BaseModel):
    bom_id: int
    product_id: int
    product_name: Optional[str] = None
    output_qty: Decimal
    unit_cost: Decimal                # تكلفة الوحدة النهائية المجمّعة
    lines: List[BomCostRollupLine] = []


class BatchTraceChild(BaseModel):
    code: str
    product_name: Optional[str] = None
    batches: List[str]         # أرقام دفعات الأوامر الفرعية


class BatchTraceOut(BaseModel):
    batch_no: str
    qty: Decimal
    cost: Decimal
    qc_status: str
    produced_at: datetime
    order_id: int
    order_code: str
    order_status: str
    product_name: Optional[str] = None
    consumptions: List[ProductionConsumptionOut] = []   # الخامات التي صُنعت منها الدفعة
    children: List[BatchTraceChild] = []                # دفعات الأوامر الفرعية المرتبطة


class DowntimeIn(BaseModel):
    started_at: datetime
    ended_at: Optional[datetime] = None   # غائبة = توقف مستمر
    minutes: Optional[int] = Field(default=None, ge=1)  # بديل عن ended_at
    reason: str = Field(min_length=1, max_length=100)
    notes: Optional[str] = Field(default=None, max_length=200)


class DowntimeOut(BaseModel):
    id: int
    line_id: int
    line_name: Optional[str] = None
    started_at: datetime
    ended_at: Optional[datetime] = None
    minutes: Optional[int] = None
    reason: str
    notes: Optional[str] = None


class LineOeeRow(BaseModel):
    line_id: int
    line_name: Optional[str] = None
    planned_minutes: int
    downtime_minutes: int
    availability_pct: Optional[float] = None
    # الجودة: دفعات معتمدة QC ÷ دفعات الأمر المنتَجة على الخط في النافذة (تدقيق 2026-11-19)
    produced_qty: float = 0.0
    passed_qty: float = 0.0
    quality_pct: Optional[float] = None
    # OEE = التوافر × الجودة — الأداء (P) يحتاج تتبع زمن تشغيل فعلي غير موجود بعد
    oee_pct: Optional[float] = None
    downtime_by_reason: List[dict] = []
    open_downtimes: int = 0


class SubcontractLineIn(BaseModel):
    product_id: int
    qty: float = Field(ge=1)


class SubcontractSendIn(BaseModel):
    lines: List[SubcontractLineIn] = Field(min_length=1)
    notes: Optional[str] = Field(default=None, max_length=200)


class SubcontractCustodyOut(BaseModel):
    id: int
    order_id: int
    subcontractor_id: Optional[int] = None
    product_id: int
    product_name: Optional[str] = None
    unit: Optional[str] = None
    qty_sent: Decimal
    qty_returned: Decimal
    outstanding: Decimal           # ما لا يزال لدى المُصنّع
    notes: Optional[str] = None


class SubcontractReportRow(BaseModel):
    subcontractor_id: Optional[int] = None
    subcontractor_name: Optional[str] = None
    order_id: int
    order_code: str
    product_id: int
    product_name: Optional[str] = None
    qty_sent: Decimal
    qty_returned: Decimal
    outstanding: Decimal
    days_out: int                  # منذ آخر حركة


class ForwardTraceBatch(BaseModel):
    batch_no: str
    qty: Decimal
    qc_status: str
    finished_lot_qty: Decimal   # الكمية المتبقية من لوط الدفعة النهائية في المخزن


class ForwardTraceOrder(BaseModel):
    order_id: int
    order_code: str
    order_status: str
    product_name: Optional[str] = None
    consumed_qty: Decimal        # ما استهلكه هذا الأمر من اللوط الخام
    batches: List[ForwardTraceBatch] = []


class ForwardTraceOut(BaseModel):
    lot_id: int
    lot_code: str
    product_id: int
    product_name: Optional[str] = None
    orders: List[ForwardTraceOrder] = []
