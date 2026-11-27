import type { PaymentMethod } from "./accounting";

export interface Party {
  id: number;
  name: string;
  code: string | null;
  contact_person: string | null;
  phone: string | null;
  email: string | null;
  address: string | null;
  is_active: boolean;
  opening_balance: string;
  balance: string; // >0: owed (customer owes us / we owe supplier); <0: credit
  credit_limit?: string | null;
  tax_registration_number?: string | null;
  price_list_id?: number | null;
  price_list_name?: string | null;
}

export type OrderStatus = "draft" | "received" | "confirmed" | "cancelled" | "partial";

export interface OrderItem {
  id: number;
  product_id: number;
  product_name?: string | null;
  returned_quantity?: number;
  received_quantity?: number; // purchase orders — المُستلم فعليًا (استلام جزئي)
  quantity: number;
  unit_cost?: string; // purchase orders
  unit_price?: string; // sales orders
}

export type PaymentStatus = "paid" | "partial" | "unpaid";

export interface Order {
  id: number;
  created_by_name?: string | null; // sales orders
  rep_id?: number | null; // sales orders — مندوب المبيعات
  rep_name?: string | null;
  safe_id?: number | null; // sales orders — اسم الخزينة
  safe_name?: string | null;
  paid_amount?: string | null;
  balance_due?: string | null;
  payment_status?: PaymentStatus | null;
  party_name?: string | null;
  supplier_id?: number; // purchase orders
  customer_id?: number; // sales orders
  warehouse_id: number;
  status: OrderStatus;
  reserved?: boolean | null; // مسودة بيع محجوزة مخزونها صراحةً
  notes: string | null;
  total_amount: string;
  created_at: string;
  items: OrderItem[];
  discount_amount?: string | null; // purchase orders
  tax_amount?: string | null; // purchase orders
  currency_id?: number | null;
  currency_code?: string | null;
  exchange_rate?: string | null;
  foreign_total?: string | null;
}

export interface ReturnItem {
  id: number;
  order_item_id: number | null;
  product_id: number;
  product_name: string | null;
  quantity: number;
  unit_price: string;
}

export interface ReturnDoc {
  id: number;
  kind: "sales" | "purchase";
  order_id: number | null;
  party_id: number | null;
  party_name: string | null;
  warehouse_id: number;
  rep_id?: number | null; // sales returns — مندوب المبيعات
  rep_name?: string | null;
  total_amount: string;
  refund_amount: string;
  method: PaymentMethod;
  notes: string | null;
  created_at: string;
  items: ReturnItem[];
}

export interface Shift {
  id: number;
  user_id: number;
  username: string;
  status: "open" | "closed";
  opened_at: string;
  closed_at: string | null;
  opening_cash: string;
  cash_in: string;
  cash_out: string;
  cash_refunds_in: string;
  cash_refunds_out: string;
  other_methods_in: string;
  expected_cash: string;
  counted_cash: string | null;
  difference: string | null;
  notes: string | null;
  is_stale: boolean;
}

export interface SalesRep {
  id: number;
  company_id: number;
  name: string;
  code: string;
  phone: string | null;
  branch_ids: number[];
  commission_percent: string;
  is_active: boolean;
  created_at: string;
}
