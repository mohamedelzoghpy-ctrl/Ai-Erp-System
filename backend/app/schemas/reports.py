"""Report schemas: dashboard, smart alerts, inventory valuation, reorder forecasts, sales/purchases summaries."""

from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel

from .common import ORMModel

class LowStockItem(ORMModel):
    id: int
    sku: str
    name: str
    quantity: float
    reorder_level: int
    shortfall: float
    min_source: Optional[str] = None  # "warehouse" عند وجود حد خاص بالمخزن وإلا "product"
    image_url: Optional[str] = None
    image_uploaded: bool = False
    supplier_name: Optional[str] = None
    warehouse_id: Optional[int] = None
    supplier_id: Optional[int] = None


class ReorderForecastItem(BaseModel):
    product_id: int
    sku: str
    name: str
    current_stock: float
    daily_sales: float
    lead_time_days: int
    safety_stock: float
    suggested_rop: float
    reorder_urgency: str  # critical | warning | healthy
    days_left: Optional[float] = None
    suggested_order_qty: float
    unit_cost: float
    estimated_cost: float
    supplier_id: Optional[int] = None
    supplier_name: Optional[str] = None
    warehouse_id: Optional[int] = None


class ReorderForecastOut(BaseModel):
    days_analyzed: int
    total_items_analyzed: int
    critical_count: int
    warning_count: int
    total_suggested_investment: float
    items: List[ReorderForecastItem]


class InventoryValuationRow(BaseModel):
    warehouse_id: Optional[int] = None
    warehouse_name: Optional[str] = None
    products: int
    units: float
    cost_value: Decimal
    sale_value: Decimal


class InventoryDetailRow(BaseModel):
    product_id: int
    sku: str
    name: str
    warehouse_id: int
    warehouse_name: str
    quantity: float
    cost_price: float
    sale_price: float
    cost_value: float
    sale_value: float


class SmartAlert(BaseModel):
    kind: str  # license | cheque_overdue | cheque_due | low_stock | near_low_stock | transfer_transit | transfer_pending | lot_expiry | stale_shift | recurring_journal | journal_approval | backup
    severity: str  # danger | warn | info
    title: str
    detail: Optional[str] = None
    count: Optional[int] = None
    link: Optional[str] = None


class SalesByDay(BaseModel):
    day: str
    orders: int
    total: Decimal


class ProfitRow(BaseModel):
    product_id: int
    sku: str
    name: str
    quantity: float
    revenue: Decimal
    cost: Decimal
    profit: Decimal
    margin_pct: Optional[Decimal] = None


class ProfitSummary(BaseModel):
    date_from: datetime
    date_to: datetime
    sales: Decimal  # confirmed sales in the period
    returns: Decimal  # customer returns made in the period
    revenue: Decimal  # sales - returns
    cost: Decimal  # cost of goods sold, net of returned goods
    profit: Decimal
    margin_pct: Optional[Decimal] = None
    by_product: List[ProfitRow]


class TopProduct(BaseModel):
    product_id: int
    sku: str
    name: str
    quantity_sold: float
    revenue: Decimal


class SalesByCustomer(BaseModel):
    customer_id: int
    customer_name: str
    orders: int
    total: Decimal


class SalesByProductSupplier(BaseModel):
    supplier_id: Optional[int] = None
    supplier_name: str
    orders: int
    total: Decimal


class SalesByCashier(BaseModel):
    username: Optional[str] = None  # None: orders made before creators were recorded
    orders: int
    total: Decimal


class SalesSummary(BaseModel):
    date_from: datetime
    date_to: datetime
    orders: int
    total: Decimal
    by_day: List[SalesByDay]
    top_products: List[TopProduct]
    by_customer: List[SalesByCustomer] = []
    by_cashier: List[SalesByCashier] = []
    by_product_supplier: List[SalesByProductSupplier] = []


class PurchaseTopProduct(BaseModel):
    product_id: int
    sku: str
    name: str
    quantity_bought: float
    spend: Decimal


class PurchaseBySupplier(BaseModel):
    supplier_id: int
    supplier_name: str
    orders: int
    total: Decimal


class PurchasesSummary(BaseModel):
    date_from: datetime
    date_to: datetime
    orders: int
    total: Decimal
    by_day: List[SalesByDay]  # same shape: day, orders, total
    top_products: List[PurchaseTopProduct]
    by_supplier: List[PurchaseBySupplier]


class Dashboard(BaseModel):
    period_days: int
    products: int
    low_stock_products: int
    warehouses: int
    suppliers: int
    customers: int
    inventory_cost_value: Decimal
    inventory_sale_value: Decimal
    sales_orders_confirmed: int
    sales_total: Decimal
    purchase_orders_received: int
    purchases_total: Decimal
    draft_sales_orders: int
    draft_purchase_orders: int
    receivables_total: Decimal = Decimal("0")
    sales_returns_total: Decimal = Decimal("0")  # returns in the same period as sales_total
    purchase_returns_total: Decimal = Decimal("0")
    payables_total: Decimal = Decimal("0")
    stale_shifts: int = 0  # cashier shifts left open too long
    sales_growth_pct: Optional[float] = None
    purchases_growth_pct: Optional[float] = None
    pending_transfers: int = 0
    cash_liquidity_total: Decimal = Decimal("0")
    safes_balance_total: Decimal = Decimal("0")
    banks_balance_total: Decimal = Decimal("0")
    lots_expiring_soon: int = 0        # لوطات تنتهي خلال 30 يومًا وما زالت بها كمية
    cheques_due_soon: int = 0          # شيكات تستحق خلال أيام (المتغير CHEQUES_DUE_DAYS)
    recurring_journals_due: int = 0    # قوالب قيود متكررة مستحقة الترحيل الآن
    pending_journal_approvals: int = 0 # قيود بانتظار اعتماد المدير
