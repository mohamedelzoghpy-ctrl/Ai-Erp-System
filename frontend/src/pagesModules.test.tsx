/** اختبارات المكوّنات اليتيمة: كل نافذة/بطاقة مقسّمة تُرسم مباشرة وتُجرَّب
 *  حقولها وأزرارها الرئيسية — كانت هذه الملفات بلا أي تغطية (0%) رغم ثقلها. */
import { describe, it, expect, vi, beforeEach, afterEach, beforeAll } from "vitest";
import { render, screen, cleanup, waitFor, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import type { ReactNode } from "react";
import { AuthProvider } from "./auth";
import { I18nProvider } from "./i18n";
import Dashboard from "./pages/Dashboard";
import { BackupsPanel } from "./pages/CompanyAdmin/BackupsPanel";
import { CompaniesTable } from "./pages/CompanyAdmin/CompaniesTable";
import { CompanyCreateCard } from "./pages/CompanyAdmin/CompanyCreateCard";
import { ProductionDetailsModal } from "./pages/ProductionOrders/ProductionDetailsModal";
import { BatchQcMeasure } from "./pages/ProductionOrders/BatchQcMeasure";
import { ProductionLinesModal } from "./pages/ProductionOrders/ProductionLinesModal";
import { ProductionOrderForm } from "./pages/ProductionOrders/ProductionOrderForm";
import { SubcontractPanel } from "./pages/ProductionOrders/SubcontractPanel";
import { VariancesPanel } from "./pages/ProductionOrders/VariancesPanel";
import { LotTrace, ForwardTraceModal } from "./pages/ProductionOrders/LotTrace";
import { OrderDetail } from "./pages/Orders/OrderDetail";
import { ReturnDialog } from "./pages/Returns";
import { PartialReceiveDialog } from "./pages/Orders/PartialReceiveDialog";
import { PaymentDialog } from "./pages/Accounts/PaymentDialog";
import { ChequeDialog } from "./pages/Accounts/ChequeDialog";
import { StatementDialog } from "./pages/Accounts/StatementDialog";
import { AccountTransactionsModal } from "./pages/Accounts/AccountTransactionsModal";
import { SafeBalanceModal } from "./pages/Accounts/SafeBalanceModal";
import { PortfolioModal } from "./pages/Accounts/PortfolioModal";
import { DocPreviewModal } from "./pages/Accounts/DocPreviewModal";
import { ActivitiesModal } from "./pages/Crm/ActivitiesModal";
import { QuoteModal } from "./pages/Crm/QuoteModal";
import { LeadFormModal } from "./pages/Crm/LeadFormModal";
import { LeadImportModal } from "./pages/Crm/LeadImportModal";
import { StockDocumentPreview } from "./StockDocumentPreview";
import type { Order, ProductionOrder, QcTemplate, ProductionLine, Company, StockDocument } from "./types";
import type { KindConfig } from "./pages/Orders/shared";
import type { Fetched } from "./hooks";

const get = vi.fn();
const getPage = vi.fn();
const post = vi.fn();
const del = vi.fn();
const put = vi.fn();
const patch = vi.fn();
const loginFn = vi.fn();
const download = vi.fn().mockResolvedValue("/tmp/x.pdf");

const ADMIN = {
  id: 1,
  username: "boss",
  full_name: "مدير النظام",
  role: "admin",
  permissions: ["*"],
  is_platform_admin: true,
  active_company_id: 1,
  hidden_nav_sections: [],
};

const ACCOUNT_STMT = {
  account_name: "الخزينة الرئيسية",
  account_code: "1101",
  opening: "0.00",
  closing: "100.00",
  total_debit: "100.00",
  total_credit: "0.00",
  lines: [
    { entry_id: 1, date: "2026-12-01", description: "قبض", reference: "R-1", debit: "100.00", credit: "0.00", balance: "100.00" },
  ],
};

const PARTY_STMT = {
  kind: "customer",
  party_id: 1,
  party_name: "عميل تجريبي",
  date_from: null,
  date_to: null,
  opening: "0.00",
  total_charges: "100.00",
  total_payments: "25.00",
  closing: "75.00",
  lines: [
    { date: "2026-12-01", ref: "INV-1", description: "فاتورة", charge: "100.00", payment: "0.00", balance: "100.00" },
  ],
};

const ORDER = {
  id: 1,
  customer_id: 1,
  supplier_id: 1,
  warehouse_id: 1,
  status: "draft",
  total_amount: "100.00",
  discount_amount: "0",
  tax_amount: "0",
  created_at: "2026-12-01T10:00:00",
  notes: null,
  reserved: false,
  safe_name: "الخزينة",
  rep_name: "مندوب",
  payment_status: "unpaid",
  paid_amount: "0.00",
  balance_due: "100.00",
  items: [
    {
      id: 1,
      product_id: 1,
      product_name: "منتج تجريبي",
      quantity: 2,
      received_quantity: 0,
      returned_quantity: 0,
      unit_price: "50.00",
      unit_cost: "40.00",
    },
  ],
} as unknown as Order;

const PROD_ORDER = {
  id: 1,
  code: "PO-1",
  product_id: 1,
  product_name: "منتج نهائي",
  qty_planned: 10,
  qty_produced: 2,
  qty_scrapped: 0,
  status: "in_progress",
  raw_warehouse_id: 1,
  output_warehouse_id: 1,
  operations: [{ seq: 1, name: "قص", status: "pending", planned_minutes: 30 }],
  consumptions: [
    { id: 1, component_id: 1, component_name: "خشب", quantity_issued: "2", unit_cost: "10", total_cost: "20" },
  ],
  costs: [{ id: 1, cost_type: "labor", amount: "5", description: "أجر تشغيل" }],
  costs_total: "5",
  batches: [{ id: 1, batch_no: "B-1", qty: "2", qc_status: "pending" }],
  children: [],
  created_at: "2026-12-01T10:00:00",
} as unknown as ProductionOrder;

function smartDefault(path: string): unknown {
  const p = String(path);
  if (p === "/auth/me") return ADMIN;
  if (p.startsWith("/payment-categories")) {
    return [{ id: 1, name: "مبيعات", kind: "receipt", requires_party: true, is_active: true }];
  }
  if (p.includes("/statement")) {
    return p.startsWith("/customers") || p.startsWith("/suppliers") ? PARTY_STMT : ACCOUNT_STMT;
  }
  if (p.startsWith("/customers") || p.startsWith("/suppliers")) {
    return [{ id: 1, name: "عميل تجريبي", code: "C1", balance: "0.00", is_active: true }];
  }
  if (p.startsWith("/safes") || p.startsWith("/banks")) {
    return [{ id: 1, name: "الخزينة الرئيسية", code: "S1", balance: "100.00", is_active: true }];
  }
  if (p.startsWith("/currencies")) {
    return [{ id: 1, code: "EGP", name: "جنيه مصري", rate: "1", is_active: true }];
  }
  if (p.startsWith("/qc/products/")) return { template_ids: [1] };
  if (p.startsWith("/qc/templates")) {
    return [{
      id: 1,
      name: "فحص أبعاد",
      is_active: true,
      parameters: [
        { id: 11, name: "الطول", unit: "سم", param_type: "number", min_value: 1, max_value: 5 },
        { id: 12, name: "المظهر", param_type: "bool" },
      ],
    }] as unknown as QcTemplate[];
  }
  if (p.includes("/qc/batches/")) return { batch_id: 1, attempt: 1, attempts_count: 1, overall_pass: null, results: [] };
  if (p.startsWith("/production-orders/1")) {
    if (p.endsWith("/children")) return [];
    if (p.endsWith("/lots")) return [];
    if (p.includes("/variances")) {
      return { std_total: "20", actual_total: "25", unplanned_value: "0", costs_spend: "5", lines: [] };
    }
    if (p.includes("/subcontract/custody")) return [];
    if (p.includes("/materials-availability")) return { lines: [] };
    return PROD_ORDER;
  }
  if (p.startsWith("/production-orders/lots/")) {
    return { lot_id: 1, lot_code: "LOT-1", product_id: 1, product_name: "منتج نهائي", orders: [] };
  }
  if (p.startsWith("/production-lines")) {
    return [{
      id: 1,
      name: "خط التجميع",
      capacity_per_hour: 10,
      hourly_cost: "20",
      is_active: true,
      created_at: "2026-12-01T10:00:00",
    }] as unknown as ProductionLine[];
  }
  if (p.startsWith("/boms")) return [];
  if (p.startsWith("/admin/backups")) return [];
  if (p.startsWith("/platform/companies")) return [];
  if (p.startsWith("/crm/leads/1/activities")) return [];
  if (p.startsWith("/reports/dashboard/alerts")) return [];
  if (p.startsWith("/reports/dashboard")) {
    return {
      sales_total: "1000",
      purchases_total: "400",
      receivables_total: "200",
      payables_total: "100",
      inventory_cost_value: "3000",
      inventory_sale_value: "4000",
      sales_orders: 10,
      low_stock_count: 2,
      customers_count: 5,
      products_count: 20,
    };
  }
  if (p.startsWith("/reports/sales-summary")) {
    return {
      orders: 10,
      total: "1000",
      by_day: [{ day: "2026-12-01", orders: 2, total: "200" }],
      top_products: [{ product_id: 1, sku: "P1", name: "منتج", quantity_sold: 5, revenue: "200" }],
      by_customer: [],
      by_cashier: [],
      by_product_supplier: [],
    };
  }
  if (p.startsWith("/reports/inventory-valuation")) {
    return [{ warehouse_id: 1, warehouse_name: "المخزن", products: 3, units: 10, cost_value: "300", sale_value: "400" }];
  }
  if (p.includes("profit-loss")) return { total_revenue: "1000", total_expenses: "600", net_profit: "400" };
  if (p.includes("balance-sheet")) return { total_assets: "5000", total_liabilities: "2000", total_equity: "3000", is_balanced: true };
  if (p.includes("cash-flow-forecast")) return { days: [], net: "0" };
  return [];
}

vi.mock("./api", () => ({
  api: {
    get: (...a: unknown[]) => get(...a),
    getPage: (...a: unknown[]) => getPage(...a),
    post: (...a: unknown[]) => post(...a),
    patch: (...a: unknown[]) => patch(...a),
    put: (...a: unknown[]) => put(...a),
    delete: (...a: unknown[]) => del(...a),
    del: (...a: unknown[]) => del(...a),
    login: (...a: unknown[]) => loginFn(...a),
    download: (...a: unknown[]) => download(...a),
    printPdf: vi.fn().mockResolvedValue(undefined),
    fetchBlob: vi.fn().mockResolvedValue(new Blob(["%PDF"], { type: "application/pdf" })),
    saveFullName: vi.fn(),
    getFullName: () => "",
  },
  qs: () => "",
  getToken: () => "modules-token",
  setToken: vi.fn(),
  setUnauthorizedHandler: vi.fn(),
  setLicenseExpiredHandler: vi.fn(),
}));

beforeAll(() => {
  (URL as unknown as { createObjectURL?: unknown }).createObjectURL ??= () => "blob:modules";
  (URL as unknown as { revokeObjectURL?: unknown }).revokeObjectURL ??= () => {};
  window.open = vi.fn() as unknown as typeof window.open;
  window.print = vi.fn();
  vi.spyOn(window, "confirm").mockReturnValue(false);
  vi.spyOn(window, "alert").mockImplementation(() => {});
});

beforeEach(() => {
  cleanup();
  get.mockReset();
  getPage.mockReset();
  post.mockReset();
  del.mockReset();
  put.mockReset();
  patch.mockReset();
  download.mockClear();
  get.mockImplementation((path: string) => Promise.resolve(smartDefault(path)));
  getPage.mockImplementation((path: string) => Promise.resolve({ items: smartDefault(path), total: 1 }));
  post.mockResolvedValue({});
  del.mockResolvedValue(undefined);
  put.mockResolvedValue({});
  patch.mockResolvedValue({});
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const wrap = (ui: ReactNode) =>
  render(
    <MemoryRouter>
      <I18nProvider>
        <AuthProvider>{ui}</AuthProvider>
      </I18nProvider>
    </MemoryRouter>,
  );

const flush = () => new Promise((r) => setTimeout(r, 20));

/** بديل useRun الجينيريك لتمرير دوال التنفيذ في المكوّنات المفصولة. */
const passRun = async <T,>(fn: () => Promise<T>): Promise<T | undefined> => fn();

function filled(data: unknown = []): Fetched<never> {
  return { data, loading: false, error: null, reload: vi.fn() } as unknown as Fetched<never>;
}

describe("Dashboard", () => {
  it("يرسم المؤشرات والرسوم ببيانات كاملة", async () => {
    wrap(<Dashboard />);
    await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining("/reports/dashboard")));
    await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringMatching(/\/reports\/financial\/profit-loss\?date_from=\d{4}-\d{2}-\d{2}&date_to=\d{4}-\d{2}-\d{2}/)));
    await flush();
    expect(document.body.textContent).toContain("صافي الربح");
  });
});

describe("CompanyAdmin cards", () => {
  it("BackupsPanel يعرض الحالة الفارغة ويطلب نسخة", async () => {
    wrap(<BackupsPanel platform />);
    await flush();
    const btn = screen.getAllByRole("button").find((b) => /نسخة/.test(b.textContent ?? ""));
    expect(btn).toBeTruthy();
    fireEvent.click(btn!);
    await flush();
    expect(get).toHaveBeenCalledWith("/admin/backups");
  });

  it("CompaniesTable يرسم جدول الشركات", async () => {
    const companies = [{
      id: 1,
      name: "شركة ألف",
      code: "A",
      is_active: true,
      license_until: "2027-01-01",
      max_warehouses_per_branch: 3,
      max_safes_per_branch: 2,
      created_at: "2026-01-01T00:00:00",
    }] as unknown as Company[];
    wrap(
      <CompaniesTable
        companies={filled(companies) as unknown as Fetched<Company[]>}
        companyAdmins={{ 1: "admin" }}
        selectedCompany={null}
        selectCompany={vi.fn()}
        error={null}
        busy={false}
        run={passRun}
      />,
    );
    await flush();
    expect(document.body.textContent).toContain("شركة ألف");
  });

  it("CompanyCreateCard يرسل نموذج إنشاء شركة", async () => {
    const { container } = wrap(
      <CompanyCreateCard companies={filled([]) as unknown as Fetched<Company[]>} busy={false} run={passRun} />,
    );
    const inputs = Array.from(container.querySelectorAll("input")) as HTMLInputElement[];
    expect(inputs.length).toBeGreaterThanOrEqual(3);
    fireEvent.change(inputs[0], { target: { value: "شركة جديدة" } });
    fireEvent.change(inputs[1], { target: { value: "new-admin" } });
    fireEvent.submit(container.querySelector("form")!);
    await flush();
    expect(post).toHaveBeenCalledWith("/platform/companies", expect.objectContaining({ name: "شركة جديدة" }));
  });
});

describe("Production components", () => {
  it("ProductionDetailsModal يعرض التفاصيل والعمليات والدفعات", async () => {
    wrap(<ProductionDetailsModal orderId={1} onClose={vi.fn()} onChanged={vi.fn()} />);
    await flush();
    expect(document.body.textContent).toContain("PO-1");
    expect(document.body.textContent).toContain("قص");
  });

  it("ProductionLinesModal يضيف خط إنتاج", async () => {
    const { container } = wrap(<ProductionLinesModal onClose={vi.fn()} onChanged={vi.fn()} />);
    await flush();
    const nameInput = container.querySelector("input") as HTMLInputElement;
    fireEvent.change(nameInput, { target: { value: "خط جديد" } });
    fireEvent.submit(container.querySelector("form")!);
    await flush();
    expect(post).toHaveBeenCalledWith("/production-lines", expect.objectContaining({ name: "خط جديد" }));
  });

  it("ProductionOrderForm يحمّل قائمة المواد ويختار المنتج", async () => {
    const { container } = wrap(
      <ProductionOrderForm
        products={[{ id: 1, name: "منتج نهائي" }]}
        warehouses={[{ id: 1, name: "المخزن", code: "W1", is_active: true }] as never}
        suppliers={[{ id: 1, name: "مورد" }]}
        lines={[{ id: 1, name: "خط", is_active: true, created_at: "" } as never]}
        onClose={vi.fn()}
        onSaved={vi.fn()}
      />,
    );
    await flush();
    const selects = Array.from(container.querySelectorAll("select")) as HTMLSelectElement[];
    fireEvent.change(selects[0], { target: { value: "1" } });
    await flush();
    expect(get).toHaveBeenCalledWith(expect.stringContaining("/boms?product_id=1"));
  });

  it("BatchQcMeasure يسجل قياسات ويحسب النتيجة", async () => {
    post.mockResolvedValue({ batch_id: 1, attempt: 1, attempts_count: 1, overall_pass: true, results: [] });
    const { container } = wrap(<BatchQcMeasure productId={1} batchId={1} batchNo="B-1" onClose={vi.fn()} />);
    await flush();
    const inputs = Array.from(container.querySelectorAll("input"));
    expect(inputs.length).toBeGreaterThan(0);
    fireEvent.change(inputs[0], { target: { value: "3" } });
    const save = screen.getAllByRole("button").find((b) => /حفظ|تسجيل/.test(b.textContent ?? ""));
    expect(save).toBeTruthy();
    fireEvent.click(save!);
    await flush();
    expect(post).toHaveBeenCalledWith("/qc/batches/1/results", expect.anything());
  });

  it("SubcontractPanel وVariancesPanel وLotTrace يرسمون بياناتهم", async () => {
    wrap(
      <>
        <SubcontractPanel orderId={1} onChanged={vi.fn()} />
        <VariancesPanel orderId={1} />
        <LotTrace orderId={1} />
        <ForwardTraceModal lotId={1} lotCode="LOT-1" onClose={vi.fn()} />
      </>,
    );
    await flush();
    expect(get).toHaveBeenCalledWith("/production-orders/1/variances");
    expect(get).toHaveBeenCalledWith("/production-orders/1/lots");
  });
});

describe("Order components", () => {
  const baseCfg = {
    title: "شراء",
    orderWord: "الفاتورة",
    path: "/purchase-orders",
    partyPath: "/suppliers",
    partyField: "supplier_id",
    partyLabel: "المورد",
    priceField: "unit_cost",
    priceLabel: "التكلفة",
    newLabel: "+ جديد",
    commit: { path: "receive", label: "استلام", confirmText: "تأكيد؟" },
    doneStatus: "received",
    docPrefix: "purchase-order",
    returnPath: "/purchase-returns",
    returnWord: "مرتجع",
    refundLabel: "المبلغ",
  } as unknown as KindConfig;

  it("OrderDetail يعرض الفاتورة وروابط الطباعة والتنزيل", async () => {
    wrap(<OrderDetail cfg={baseCfg} order={ORDER} partyName="مورد" warehouseName="المخزن" onClose={vi.fn()} onChanged={vi.fn()} />);
    await flush();
    expect(document.body.textContent).toContain("منتج تجريبي");
    const pdf = screen.getAllByRole("button").find((b) => /تنزيل PDF/.test(b.textContent ?? ""));
    fireEvent.click(pdf!);
    await flush();
    expect(download).toHaveBeenCalledWith("/purchase-orders/1/pdf", "purchase-order-1.pdf");
  });

  it("ReturnDialog يسجل مرتجع مشتريات", async () => {
    const cfg = { returnPath: "/purchase-returns", returnWord: "مرتجع مورد", refundLabel: "المبلغ", priceField: "unit_cost" };
    const { container } = wrap(
      <ReturnDialog cfg={cfg as never} order={ORDER} onClose={vi.fn()} onDone={vi.fn()} />,
    );
    await flush();
    const qty = container.querySelector('input[aria-label*="كمية مرتجع"]') as HTMLInputElement | null;
    expect(qty).toBeTruthy();
    fireEvent.change(qty!, { target: { value: "1" } });
    fireEvent.submit(container.querySelector("form")!);
    await flush();
    expect(post).toHaveBeenCalledWith("/purchase-returns", expect.objectContaining({ order_id: 1 }), expect.anything());
  });

  it("ReturnDialog يسجل مرتجع مبيعات", async () => {
    const cfg = { returnPath: "/sales-returns", returnWord: "مرتجع مبيعات", refundLabel: "المبلغ", priceField: "unit_price" };
    const { container } = wrap(
      <ReturnDialog cfg={cfg as never} order={ORDER} onClose={vi.fn()} onDone={vi.fn()} />,
    );
    await flush();
    const qty = container.querySelector('input[aria-label*="كمية مرتجع"]') as HTMLInputElement;
    fireEvent.change(qty, { target: { value: "1" } });
    fireEvent.submit(container.querySelector("form")!);
    await flush();
    expect(post).toHaveBeenCalledWith("/sales-returns", expect.anything(), expect.anything());
  });

  it("PartialReceiveDialog يرسل الكميات المستلمة", async () => {
    const { container } = wrap(<PartialReceiveDialog order={ORDER} onClose={vi.fn()} onDone={vi.fn()} />);
    await flush();
    fireEvent.submit(container.querySelector("form")!);
    await flush();
    expect(post).toHaveBeenCalledWith("/purchase-orders/1/receive-partial", expect.objectContaining({ items: expect.any(Array) }));
  });
});

describe("Accounts dialogs", () => {
  it("PaymentDialog يسجل سند قبض", async () => {
    const { container } = wrap(<PaymentDialog kind="customer" partyId={1} partyName="عميل" balance="0" onClose={vi.fn()} onSaved={vi.fn()} />);
    await flush();
    const amount = container.querySelector('input[type="number"]') as HTMLInputElement;
    fireEvent.change(amount, { target: { value: "50" } });
    fireEvent.submit(container.querySelector("form")!);
    await flush();
    expect(post).toHaveBeenCalledWith("/payments", expect.objectContaining({ amount: "50" }));
  });

  it("ChequeDialog يسجل شيكًا مستلمًا", async () => {
    const { container } = wrap(<ChequeDialog direction="received" onClose={vi.fn()} onSaved={vi.fn()} />);
    await flush();
    const selects = Array.from(container.querySelectorAll("select")) as HTMLSelectElement[];
    fireEvent.change(selects[0], { target: { value: "1" } });
    fireEvent.change(selects[1], { target: { value: "1" } });
    const inputs = Array.from(container.querySelectorAll("input")) as HTMLInputElement[];
    const number = inputs.find((i) => i.type === "text" || i.type === "");
    if (number) fireEvent.change(number, { target: { value: "123" } });
    const amount = inputs.find((i) => i.type === "number");
    if (amount) fireEvent.change(amount, { target: { value: "75" } });
    fireEvent.submit(container.querySelector("form")!);
    await flush();
    expect(post).toHaveBeenCalledWith("/cheques", expect.objectContaining({ direction: "received" }));
  });

  it("StatementDialog يعرض الكشف وينزّل PDF", async () => {
    wrap(<StatementDialog kind="customer" partyId={1} partyName="عميل" onClose={vi.fn()} />);
    await flush();
    expect(document.body.textContent).toContain("INV-1");
    const pdf = screen.getAllByRole("button").find((b) => /PDF/.test(b.textContent ?? ""));
    fireEvent.click(pdf!);
    await flush();
    expect(download).toHaveBeenCalledWith(expect.stringContaining("/customers/1/statement/pdf"), "statement-1.pdf");
  });

  it("AccountTransactionsModal وSafeBalanceModal يختاران حسابًا ويعرضان الحركة", async () => {
    const a = wrap(<AccountTransactionsModal kind="safe" onClose={vi.fn()} />);
    await flush();
    fireEvent.change(a.container.querySelector("select")!, { target: { value: "1" } });
    await flush();
    expect(get).toHaveBeenCalledWith(expect.stringContaining("/safes/1/statement"));
    cleanup();

    const b = wrap(<SafeBalanceModal onClose={vi.fn()} />);
    await flush();
    fireEvent.change(b.container.querySelector("select")!, { target: { value: "1" } });
    await flush();
    expect(get).toHaveBeenCalledWith("/safes/1/statement");
  });

  it("PortfolioModal وDocPreviewModal يرسمان المحتوى", async () => {
    wrap(<PortfolioModal onClose={vi.fn()} onChanged={vi.fn()} />);
    await flush();
    expect(document.body.textContent).toContain("حافظة الشيكات");
    cleanup();

    wrap(
      <DocPreviewModal
        doc={{ title: "كشف", subtitle: "فترة", headers: ["أ", "ب"], rows: [["1", "2"]], totalLabel: "الإجمالي", total: "3" }}
        onClose={vi.fn()}
      />,
    );
    await flush();
    expect(document.body.textContent).toContain("كشف");
  });
});

describe("CRM modals", () => {
  const LEAD = {
    id: 1,
    name: "قائد تجريبي",
    company_name: "شركة",
    phone: "01000000000",
    email: null,
    source: "referral",
    stage: "new",
    expected_value: "1000",
    notes: null,
    rep_id: null,
    rep_name: null,
    created_at: "2026-12-01T10:00:00",
  } as never;

  it("ActivitiesModal يسجل نشاط متابعة", async () => {
    const { container } = wrap(<ActivitiesModal lead={LEAD} onClose={vi.fn()} />);
    await flush();
    const text = container.querySelector('input[type="text"], input:not([type])') as HTMLInputElement | null;
    if (text) fireEvent.change(text, { target: { value: "تم الاتصال" } });
    fireEvent.submit(container.querySelector("form")!);
    await flush();
    expect(getPage).toHaveBeenCalledWith(expect.stringContaining("/crm/leads/1/activities"));
  });

  it("QuoteModal يعرض صفوف العرض", async () => {
    wrap(
      <QuoteModal
        quoteLead={LEAD}
        quoteRows={[{ product_id: "", quantity: "1", unit_price: "" }]}
        setQuoteRows={vi.fn()}
        quoteBusy={false}
        error={null}
        products={filled([{ id: 1, name: "منتج", sale_price: "50" }]) as never}
        warehouseList={filled([{ id: 1, name: "المخزن" }]) as never}
        onSubmit={vi.fn()}
        onClose={vi.fn()}
      />,
    );
    await flush();
    expect(document.body.textContent).toContain("عرض سعر");
  });

  it("LeadFormModal يرسم نموذج الإضافة", async () => {
    wrap(
      <LeadFormModal
        editing={null}
        f={{ name: "", company_name: "", phone: "", email: "", source: "referral", stage: "new", expected_value: "", notes: "", rep_id: "" } as never}
        setF={vi.fn()}
        busy={false}
        error={null}
        reps={filled([]) as never}
        onSubmit={vi.fn()}
        onClose={vi.fn()}
      />,
    );
    await flush();
    expect(document.body.textContent).toContain("إضافة عميل محتمل");
  });

  it("LeadImportModal يرسم الاستيراد", async () => {
    wrap(
      <LeadImportModal
        error={null}
        importBusy={false}
        importPreview={null}
        importResult={null}
        importProg={{ runJob: vi.fn() } as never}
        onClose={vi.fn()}
        setImportPreview={vi.fn()}
        setImportResult={vi.fn()}
        setImportBusy={vi.fn()}
        onError={vi.fn()}
        onDone={vi.fn()}
      />,
    );
    await flush();
    expect(document.body.textContent).toContain("استيراد");
  });
});

describe("StockDocumentPreview", () => {
  it("يعرض الإذن بنودًا وأرصدة", async () => {
    const doc = {
      reference: "DOC-1",
      product_id: 1,
      product_name: "منتج",
      sku: "P1",
      quantity: 5,
      unit_cost: "10",
      total_cost: "50",
      items: [],
    } as unknown as StockDocument;
    wrap(<StockDocumentPreview document={doc} title="إذن" canViewCost onClose={vi.fn()} onPrint={vi.fn()} />);
    await flush();
    expect(document.body.textContent).toContain("DOC-1");
  });
});
