export interface MrpRow {
  warehouse_id?: number;
  warehouse_name?: string;
  company_stock?: number;
  local_shortage?: number;
  incoming?: number;
  incoming_used?: number;
  draft_purchases?: number;
  transfers?: { warehouse_id: number; warehouse_name: string; quantity: number }[];
  product_id: number;
  sku: string;
  name: string;
  level: number;
  gross: number;
  on_hand: number;
  net: number;
  action: "produce" | "purchase" | "transfer" | "none";
  suggested_qty: number;
  supplier_id?: number | null;
  supplier_name?: string | null;
  bom_id?: number | null;
}

export interface MrpSummary {
  direct_shortages: number;
  component_shortages: number;
  produce_count: number;
  purchase_count: number;
}

export interface MrpReport {
  generated_at: string;
  include_safety: boolean;
  summary: MrpSummary;
  rows: MrpRow[];
}

export interface BomItem {
  id?: number;
  component_id: number;
  component_name?: string | null;
  component_code?: string | null;
  component_unit?: string | null;
  qty_per_output: string;
  scrap_pct: string;
  notes?: string | null;
}

export interface BomOperation {
  id?: number;
  seq: number;
  name: string;
  work_center_id?: number | null;
  work_center_name?: string | null;
  run_minutes_per_unit: number;
  notes?: string | null;
}

export interface Bom {
  id: number;
  product_id: number;
  product_name?: string | null;
  version: string;
  output_qty: number;
  is_active: boolean;
  valid_from?: string | null;
  valid_to?: string | null;
  notes?: string | null;
  items: BomItem[];
  operations: BomOperation[];
  created_at: string;
}

export interface ProductionConsumption {
  component_id: number;
  component_name?: string | null;
  component_unit?: string | null;
  qty: number;
  unit_cost: string;
  total_cost: string;
}

export type ProductionOrderStatus = "draft" | "in_progress" | "completed" | "cancelled";
export type ProductionCostType = "labor" | "overhead" | "subcontract";

export const PRODUCTION_STATUS_LABEL: Record<ProductionOrderStatus, string> = {
  draft: "مسودة",
  in_progress: "قيد التنفيذ",
  completed: "مكتمل",
  cancelled: "ملغي",
};

export interface ProductionCost {
  id: number;
  cost_type: "labor" | "overhead";
  amount: string;
  description?: string | null;
  created_at: string;
}

export interface ProductionBatch {
  id: number;
  batch_no: string;
  qty: number;
  cost: string;
  qc_status: "pending" | "passed" | "rejected";
  produced_at: string;
  notes?: string | null;
}

export interface ProductionChildOrder {
  id: number;
  code: string;
  product_id: number;
  product_name?: string | null;
  qty_planned: number;
  status: ProductionOrderStatus;
}

/** مرحلة من مسار التشغيل المثبت على أمر التصنيع (snapshot) — تدقيق 2026-11-19. */
export interface ProductionOperation {
  id: number;
  seq: number;
  name: string;
  work_center_id?: number | null;
  work_center_name?: string | null;
  run_minutes_per_unit: number;
  status: "pending" | "in_progress" | "done";
  qty_done: number;
  qty_scrapped: number;
  issued: boolean;
  completed_at?: string | null;
  started_at?: string | null;
  operator_name?: string | null;
}

export interface ProductionOrder {
  shift_plan?: { start: string; end: string; minutes: number; shift: string; operation: string; resource: string }[] | null;
  id: number;
  code: string;
  product_id: number;
  product_name?: string | null;
  bom_id?: number | null;
  qty_planned: number;
  qty_produced: number;
  qty_scrapped: number;
  is_late?: boolean;
  status: ProductionOrderStatus;
  raw_warehouse_id: number;
  raw_warehouse_name?: string | null;
  output_warehouse_id: number;
  output_warehouse_name?: string | null;
  subcontractor_id?: number | null;
  subcontractor_name?: string | null;
  production_line_id?: number | null;
  production_line_name?: string | null;
  parent_order_id?: number | null;
  priority?: number; // أولوية الجدولة 1-9 (1 أعلى) — يدعم sort=priority
  operations?: ProductionOperation[]; // مسار التشغيل المثبت على الأمر (صرف مرحلي + تقدم)
  scheduled_date?: string | null;
  notes?: string | null;
  consumptions: ProductionConsumption[];
  costs: ProductionCost[];
  costs_total?: string;
  batches: ProductionBatch[];
  children: ProductionChildOrder[];
  created_at: string;
  std_unit_cost?: number | null;
  estimated_minutes?: number | null;
  materials_available?: boolean | null;
}

export interface ProductionLine {
  id: number;
  name: string;
  capacity_per_hour?: number | null;
  hourly_cost?: string | null;
  is_active: boolean;
  created_at: string;
}

export interface WipOrder {
  id: number;
  code: string;
  product_id: number;
  product_name?: string | null;
  qty_planned: number;
  qty_produced: number;
  remaining: number;
  materials: string;
  costs: string;
  wip_value: string;
  unit_cost: string;
  scheduled_date?: string | null;
}

export interface ManufacturingReportLine {
  order_id: number;
  code: string;
  product_name?: string | null;
  qty_planned: number;
  qty_produced: number;
  materials: string;
  costs: string;
  total: string;
  unit_cost: string;
  variance: string;
  std_unit_cost?: number | null;
  variance_std?: number | null;
}

export interface ManufacturingByProduct {
  product_id: number;
  product_name?: string | null;
  orders: number;
  qty_produced: number;
  total: string;
}

export interface ManufacturingReportOut {
  date_from?: string | null;
  date_to?: string | null;
  lines: ManufacturingReportLine[];
  total_orders: number;
  total_qty_produced: number;
  total_materials: string;
  total_costs: string;
  total: string;
  total_variance: string;
  by_product: ManufacturingByProduct[];
  total_variance_std?: number | null;
}

export interface WorkCenter {
  id: number;
  name: string;
  capacity_per_hour?: number | null;
  hourly_cost?: string | null;
  notes?: string | null;
  is_active: boolean;
}

export interface WorkCenterPerf {
  date_from?: string | null;
  date_to?: string | null;
  rows: WorkCenterPerfRow[];
}

export interface MaterialsAvailability {
  order_id: number;
  code: string;
  warehouse_name?: string | null;
  lines: MaterialsAvailabilityItem[];
  all_available: boolean;
  missing_count: number;
}

export interface QcTemplate {
  id: number;
  name: string;
  description?: string | null;
  is_active: boolean;
  parameters: QcParameter[];
}
export interface QcParameter {
  id: number;
  name: string;
  unit?: string | null;
  param_type: string;
  min_value?: number | null;
  max_value?: number | null;
}

export interface QcMeasurementsOut {
  batch_id: number;
  attempt?: number;
  attempts_count?: number;
  overall_pass?: boolean | null;
  results: { parameter_id: number; parameter_name: string; unit?: string | null; value_num?: number | null; value_text?: string | null; pass_fail?: boolean | null; attempt?: number }[];
}

export interface ForwardTraceOut {
  lot_id: number;
  lot_code: string;
  product_id: number;
  product_name?: string | null;
  orders: { order_id: number; order_code: string; order_status: string; product_name?: string | null; consumed_qty: string | number; batches: { batch_no: string; qty: string | number; qc_status: string; finished_lot_qty: string | number }[] }[];
}

export interface OeeRow {
  line_id: number;
  line_name?: string | null;
  planned_minutes: number;
  downtime_minutes: number;
  availability_pct?: number | null;
  produced_qty: number;
  passed_qty: number;
  quality_pct?: number | null;
  oee_pct?: number | null;
  downtime_by_reason: { reason: string; minutes: number }[];
  open_downtimes: number;
}

export interface SubReportRow {
  subcontractor_id?: number | null;
  subcontractor_name?: string | null;
  order_id: number;
  order_code: string;
  product_id: number;
  product_name?: string | null;
  qty_sent: string | number;
  qty_returned: string | number;
  outstanding: string | number;
  days_out: number;
}

export interface SubCustodyRow {
  id: number;
  order_id: number;
  subcontractor_id?: number | null;
  product_id: number;
  product_name?: string | null;
  unit?: string | null;
  qty_sent: string | number;
  qty_returned: string | number;
  outstanding: string | number;
  notes?: string | null;
}

export interface MaterialsAvailabilityItem {
  component_id: number;
  component_name?: string | null;
  component_unit?: string | null;
  required: string;
  available: string;
  unit_cost: string;
  enough: boolean;
  staged?: boolean;
}
export interface MaterialsAvailability {
  ok: boolean;
  shortages: MaterialsAvailabilityItem[];
}

export interface WorkCenterPerfOut {
  loads?: { work_center_id: number; name: string; day: string | null; order_codes: string[];
    remaining_minutes: number; unknown_durations: number; active: boolean }[];
  rows: WorkCenterPerfRow[];
  total_planned_minutes: number;
  total_actual_minutes: number;
}

export interface WorkCenterPerfRow {
  work_center_id: number;
  name: string;
  orders_count: number;
  qty_done: number;
  qty_scrapped: number;
  actual_minutes: number;
  planned_minutes: number;
  utilization: number;
}
