export interface CostCenter {
  id: number;
  code: string;
  name: string;
  is_active: boolean;
  created_at: string;
}

export interface FiscalYear {
  id: number;
  name: string;
  start_date: string;
  end_date: string;
  is_closed: boolean;
  created_at: string;
}

export interface FixedAsset {
  id: number;
  code: string;
  name: string;
  asset_type: string;
  purchase_date: string;
  cost: string;
  accumulated_depreciation: string;
  current_book_value: string;
  depreciation_method: string;
  useful_life_years: number;
  salvage_value: string;
  is_active: boolean;
  created_at: string;
}

export interface JournalEntry {
  status?: string;
  approved_by?: number | null;
  approved_at?: string | null;
  id: number;
  date: string | null;
  description: string;
  reference: string | null;
  created_at: string;
  items: { id: number; account_id: number; account_name?: string | null; debit: string; credit: string; cost_center_id: number | null; notes: string | null }[];
}

export type PaymentMethod = "cash" | "bank" | "wallet" | "cheque";

export interface PaymentCategory {
  id: number;
  name: string;
  kind: "receipt" | "payment";
  requires_party: boolean; // false = سند بدون عميل/مورد (إيراد/مصروف عام)
}

export type ChequeDirection = "received" | "issued";
export type ChequeStatus = "under_collection" | "issued" | "collected" | "cashed" | "returned";

export interface Cheque {
  id: number;
  direction: ChequeDirection;
  number: string;
  bank_id: number;
  bank_name?: string | null;
  bank_branch_name?: string | null; // فرع البنك
  company_name?: string | null;
  amount: string;
  customer_id: number | null;
  supplier_id: number | null;
  party_name: string | null;
  cheque_date: string;
  due_date: string | null;
  status: ChequeStatus;
  payment_id: number | null;
  notes: string | null;
  created_at: string;
}

export interface AccountStatementLine {
  entry_id: number;
  date: string;
  description: string | null;
  reference: string | null;
  debit: string; // داخل (للخزينة/البنك)
  credit: string; // خارج
  balance: string;
}

export interface AccountStatementOut {
  account_name: string;
  account_code: string;
  opening: string;
  closing: string;
  total_debit: string;
  total_credit: string;
  lines: AccountStatementLine[];
}

export interface ReconcileLine {
  account_id: number;
  code: string;
  name: string;
  type: string;
  stored: string;
  ledger: string;
  drift: string;
}

export interface ReconcileOut {
  lines: ReconcileLine[];
  total_stored: string;
  total_ledger: string;
  total_drift: string;
  changed: number;
  journal_entry_id?: number | null;
}

export interface Payment {
  id: number;
  kind: "receipt" | "payment";
  currency_id?: number | null;
  currency_code?: string | null;
  exchange_rate?: string | null;
  foreign_amount?: string | null;
  customer_id: number | null;
  supplier_id: number | null;
  category_id?: number | null; // بند القبض / الصرف
  category_name?: string | null;
  company_name?: string | null;
  safe_branch_name?: string | null; // فرع الخزينة
  party_name: string | null;
  amount: string;
  method: PaymentMethod;
  reference: string | null;
  notes: string | null;
  paid_on: string;
  status: "posted" | "voided";
  created_at: string;
}

export interface StatementLine {
  date: string;
  type: "sale" | "purchase" | "receipt" | "payment";
  ref: string;
  description: string;
  charge: string;
  payment: string;
  balance: string;
}

export interface Statement {
  kind: "customer" | "supplier";
  party_id: number;
  party_name: string;
  date_from: string | null;
  date_to: string | null;
  opening: string;
  lines: StatementLine[];
  total_charges: string;
  total_payments: string;
  closing: string;
}

export interface ChartAccount {
  id: number;
  code: string;
  name: string;
  parent_id: number | null;
  type: "asset" | "liability" | "equity" | "revenue" | "expense";
  is_group: boolean;
  is_active: boolean;
  balance: string;
}

// ---------- Accounting upgrades 2026-11 (recurring / bank rec / fiscal periods) ----------
export interface RecurringJournal {
  id: number;
  name: string;
  description: string;
  reference: string | null;
  frequency: string;
  day_of_month: number;
  next_run_date: string;
  is_active: boolean;
  items: { account_id: number; debit: string; credit: string; cost_center_id: number | null; notes: string | null }[];
  last_run_entry_id: number | null;
}

export interface BankStatementLine {
  id: number;
  bank_id: number;
  value_date: string;
  description: string;
  amount: string;
  reference: string | null;
  matched_payment_id: number | null;
  posted_in_entry_id?: number | null;
  matched_payment_reference?: string | null;
}

export interface BankRecSummary {
  bank_id: number;
  statement_balance: string;
  ledger_balance: string;
  matched_total: string;
  unmatched_count: number;
  difference: string;
}

export interface FiscalPeriod {
  id: number;
  fiscal_year_id: number;
  name: string;
  start_date: string;
  end_date: string;
  is_closed: boolean;
}

export interface Currency {
  id: number;
  code: string;
  name: string;
  rate: string;
  is_active: boolean;
  updated_at: string | null;
}
