import type { ORMModel } from "./platform";

export interface Warehouse {
  id: number;
  name: string;
  code: string;
  location: string | null;
  is_active: boolean;
  is_transit?: boolean; // المخزن العابر — لا يظهر بقوائم التشغيل
  branch_id: number;
}

export interface Product {
  id: number;
  sku: string;
  name: string;
  description: string | null;
  unit: string;
  cost_price: string;
  sale_price: string;
  quantity: number; // total over all warehouses
  reorder_level: number;
  qc_required?: boolean; // مادة حساسة: بوابة فحص جودة الاستلام PO_QC_GATE
  serial_tracking?: boolean; // تتبع أرقام تسلسلية (استلام يسجل + بيع يربط)
  backflush_enabled?: boolean; // تصنيع سريع: أوامره تُنتج من المسودة وتُصرف خاماتها آليًا على الإنتاج الفعلي
  warranty_months?: number | null; // مدة الضمان بالشهور
  is_active: boolean;
  warehouse_id: number | null;
  supplier_id: number | null;
  image_url?: string | null; // صورة من رابط إنترنت
  image_uploaded?: boolean; // صورة مرفوعة من الجهاز تُستخدم عبر /products/{id}/image
  warehouse_quantity?: number; // on-hand in one warehouse, when asked with stock_warehouse_id
  warehouse_available_to_issue?: number; // on-hand less pending transfer reservations
  warehouse_min_level?: number | null;
  warehouse_max_level?: number | null; // حد أقصى (min-max) يقود اقتراحات الشراء
  // حسابات التوفر (مع with_availability=true أو بطاقة الصنف)
  available_to_promise?: number | null; // الرصيد − الحجوزات
  reserved?: number | null; // الحجوزات الصريحة لمسودات البيع
  awaiting_delivery?: number | null; // المؤكدة غير المسلّمة
}

export interface OutgoingStockIssue {
  reference: string;
  branch_id: number;
  branch_name: string;
  warehouse_id: number;
  warehouse_name: string;
  product_id: number;
  product_name: string;
  sku: string;
  quantity: number;
  unit_cost: string | null;
  total_cost: string | null;
  reason: string;
  created_at: string;
}

export interface StockDocument {
  id: number;
  reference: string;
  branch_id: number;
  branch_name: string;
  warehouse_id: number;
  warehouse_name: string;
  product_id: number;
  product_name: string;
  sku: string;
  quantity: number;
  reason: string;
  created_at: string;
  qc_pending?: boolean;
  unit_cost?: string | null;
  total_cost?: string | null;
  warehouse_balance?: number;
  items?: StockDocumentLine[];
}

export interface StockDocumentLine {
  movement_id: number;
  product_id: number;
  product_name: string;
  sku: string;
  quantity: number;
  warehouse_balance?: number;
  unit_cost?: string | null;
  total_cost?: string | null;
  serials?: string[];
}

export interface IncomingStockReceipt {
  reference: string;
  branch_id: number;
  branch_name: string;
  warehouse_id: number;
  warehouse_name: string;
  product_id: number;
  product_name: string;
  sku: string;
  quantity: number;
  unit_cost: string | null;
  total_cost: string | null;
  reason: string;
  created_at: string;
  qc_pending: boolean;
}

export interface StockMovement {
  id: number;
  product_id: number;
  warehouse_id: number | null;
  change: number;
  reason: string;
  reference: string | null;
  created_at: string;
}

export interface LowStockItem {
  id: number;
  sku: string;
  name: string;
  quantity: number;
  reorder_level: number;
  shortfall: number;
  image_url?: string | null;
  image_uploaded?: boolean;
  supplier_name?: string | null;
  warehouse_id: number | null;
}

export interface SerialRow {
  id: number;
  product_id: number;
  warehouse_id: number;
  warehouse_name?: string | null;
  serial: string;
  status: "in_stock" | "sold";
  source_ref?: string | null;
  sale_ref?: string | null;
  received_at?: string | null;
  sold_at?: string | null;
  warranty_end?: string | null;
}

export interface StockTransfer {
  traces?: { product_id: number; allocations: {
    lot_code: string | null; serials: string[]; outcomes: ("accepted" | "rejected")[]; quantity: string; accepted: string; rejected: string;
  }[] }[];
  id: number;
  from_warehouse_id: number;
  from_warehouse_name: string | null;
  to_warehouse_id: number;
  to_warehouse_name: string | null;
  notes: string | null;
  status: "pending" | "in_transit" | "completed" | "rejected" | "cancelled" | "approved";
  valuation: "cost" | "sale";
  booked_value?: string | null; // القيمة المحجوزة في «مخزون تحت النقل» 1103
  username: string | null;
  approved_by: number | null;
  approved_at: string | null;
  rejection_reason: string | null;
  created_at: string;
  items: { product_id: number; sku: string | null; product_name: string | null; quantity: number; received_quantity?: number; rejected_quantity?: number }[];
}

export interface StocktakeLine {
  product_id: number;
  sku: string | null;
  product_name: string | null;
  system_qty: number | null; // مخفي في الجرد الأعمي حتى الاعتماد
  counted_qty: number | null;
  difference: number | null;
}

export interface Stocktake {
  id: number;
  status: "open" | "review" | "applied" | "cancelled";
  mode: "open" | "blind";
  warehouse_id: number | null;
  warehouse_name: string | null;
  notes: string | null;
  username: string | null;
  created_at: string;
  applied_at: string | null;
  lines_total: number;
  lines_counted: number;
  lines_with_difference: number;
  lines: StocktakeLine[] | null;
}

export interface ProductStockRow {
  warehouse_id: number;
  warehouse_name: string;
  quantity: number;
}

export interface StockLot extends ORMModel {
  company_id: number;
  product_id: number;
  warehouse_id: number;
  lot_code: string;
  source: string;
  reference: string | null;
  qty_received: number;
  qty_remaining: number;
  expiry_date?: string | null;
  product_name?: string | null;
  warehouse_name?: string | null;
  created_at: string;
}
