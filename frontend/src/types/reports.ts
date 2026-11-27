export interface StockAnalyticsRow {
  product_id: number;
  sku: string;
  name: string;
  unit: string;
  stock_qty: number;
  stock_value: number;
  sold_qty: number;
  sold_value: number;
  turnover: number | null; // مبيعات الفترة ÷ الرصيد الحالي
  last_sale: string | null;
  days_idle: number | null;
  abc_class: "A" | "B" | "C" | null;
  is_dead: boolean;
}

export interface StockAnalyticsReport {
  days: number;
  dead_days: number;
  generated_at: string;
  summary: {
    total_value: number;
    dead_count: number;
    dead_value: number;
    sold_value_period: number;
    class_a_value: number;
  };
  rows: StockAnalyticsRow[];
}

export interface InventoryValuationRow {
  warehouse_id: number | null;
  warehouse_name: string | null;
  products: number;
  units: number;
  cost_value: string;
  sale_value: string;
}

export interface InventoryDetailRow {
  product_id: number;
  sku: string;
  name: string;
  warehouse_id: number;
  warehouse_name: string;
  quantity: number;
  cost_price: number;
  sale_price: number;
  cost_value: number;
  sale_value: number;
}

export interface SmartAlert {
  kind: string;
  severity: "danger" | "warn" | "info";
  title: string;
  detail?: string | null;
  count?: number | null;
  link?: string | null;
}

export interface DayTotal {
  day: string;
  orders: number;
  total: string;
}

export interface SalesSummary {
  orders: number;
  total: string;
  by_day: DayTotal[];
  top_products: { product_id: number; sku: string; name: string; quantity_sold: number; revenue: string }[];
  by_customer: { customer_id: number; customer_name: string; orders: number; total: string }[];
  by_cashier: { username: string | null; orders: number; total: string }[];
  by_product_supplier: { supplier_id: number | null; supplier_name: string; orders: number; total: string }[];
}

export interface ProfitRow {
  product_id: number;
  sku: string;
  name: string;
  quantity: number;
  revenue: string;
  cost: string;
  profit: string;
  margin_pct: string | null;
}

export interface ProfitSummary {
  sales: string;
  returns: string;
  revenue: string;
  cost: string;
  profit: string;
  margin_pct: string | null;
  by_product: ProfitRow[];
}

export interface PurchasesSummary {
  orders: number;
  total: string;
  by_day: DayTotal[];
  top_products: { product_id: number; sku: string; name: string; quantity_bought: number; spend: string }[];
  by_supplier: { supplier_id: number; supplier_name: string; orders: number; total: string }[];
}

export interface Dashboard {
  period_days: number;
  lots_expiring_soon?: number;
  cheques_due_soon?: number;
  recurring_journals_due?: number;
  pending_journal_approvals?: number;
  products: number;
  low_stock_products: number;
  warehouses: number;
  suppliers: number;
  customers: number;
  inventory_cost_value: string;
  inventory_sale_value: string;
  sales_orders_confirmed: number;
  sales_total: string;
  purchase_orders_received: number;
  purchases_total: string;
  draft_sales_orders: number;
  draft_purchase_orders: number;
  receivables_total: string;
  sales_returns_total: string;
  purchase_returns_total: string;
  payables_total: string;
  stale_shifts?: number;
  sales_growth_pct?: number | null;
  purchases_growth_pct?: number | null;
  pending_transfers?: number;
  cash_liquidity_total?: string;
  safes_balance_total?: string;
  banks_balance_total?: string;
}

export interface BalanceRow {
  party_id: number;
  name: string;
  phone: string | null;
  balance: string;
}

export interface BalancesReport {
  total: string;
  rows: BalanceRow[];
}

export interface AgingRow {
  party_id: number;
  name: string;
  phone: string | null;
  opening: string;
  current: string;
  d31_60: string;
  d61_90: string;
  d90_plus: string;
  total: string;
}

export interface AgingReport {
  as_of: string;
  total_opening: string;
  total_current: string;
  total_d31_60: string;
  total_d61_90: string;
  total_d90_plus: string;
  total_total: string;
  rows: AgingRow[];
}
