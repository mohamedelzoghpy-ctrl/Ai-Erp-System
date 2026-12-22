/** تمارين النماذج: لكل صفحة كبيرة — افتح زر «جديد/إضافة/إنشاء»، املأ النافذة،
 *  أرسل النموذج، ثم جرّب أزرار العرض/التعديل في أول صف. الهدف تغطية أجسام
 *  النماذج والمعالجات التي لا يصلها اختبار الرسم الأول. */
import { describe, it, expect, vi, beforeEach, afterEach, beforeAll } from "vitest";
import { render, cleanup, waitFor, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import type { ReactNode } from "react";
import { AuthProvider } from "./auth";
import { I18nProvider } from "./i18n";
import Products from "./pages/Products";
import Transfers from "./pages/Transfers";
import Boms from "./pages/Boms";
import Users from "./pages/Users";
import { Warehouses, Suppliers, Customers } from "./pages/MasterData";
import Stocktakes from "./pages/Stocktakes";
import SalesReps from "./pages/SalesReps";
import Quality from "./pages/Quality";
import Budgets from "./pages/Budgets";
import Permissions from "./pages/Permissions";
import DocTemplatesPage from "./pages/DocTemplatesPage";
import IncomingStock from "./pages/IncomingStock";
import OutgoingStock from "./pages/OutgoingStock";
import { ReportsSales, ReportsInventory } from "./pages/Reports";
import { ReportsAnalytics } from "./pages/ReportsAnalytics";
import { Taxes } from "./pages/Taxes";
import CompanyAdmin from "./pages/CompanyAdmin";
import { HrEmployees } from "./pages/hr/Employees";
import { HrPayrollPage } from "./pages/hr/Payroll";
import { HrAttendancePage } from "./pages/hr/Attendance";
import { HrTalentPage } from "./pages/hr/Talent";
import { HrSettings } from "./pages/hr/Settings";
import Eta from "./pages/Eta";
import Crm from "./pages/Crm";
import Returns from "./pages/Returns";
import Pos from "./pages/Pos";

const get = vi.fn();
const getPage = vi.fn();
const post = vi.fn();
const del = vi.fn();
const put = vi.fn();
const patch = vi.fn();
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

const PRODUCT = {
  id: 1,
  sku: "P-1",
  name: "منتج تجريبي",
  category_id: 1,
  category_name: "عام",
  unit: "قطعة",
  cost_price: "10.00",
  sale_price: "15.00",
  min_qty: "1",
  is_active: true,
  serial_tracking: false,
  batch_tracking: false,
  barcode: null,
  image_url: null,
  tax_rate: null,
};

const WAREHOUSE = { id: 1, name: "المخزن الرئيسي", code: "W1", location: "القاهرة", is_active: true, is_transit: false, branch_id: 1 };
const PARTY = { id: 1, name: "طرف تجريبي", code: "C1", contact_person: null, phone: "01000000000", email: null, address: null, is_active: true, opening_balance: "0", balance: "0" };

const ORDER = {
  id: 1,
  code: "SO-1",
  customer_id: 1,
  customer_name: "عميل",
  supplier_id: 1,
  supplier_name: "مورد",
  warehouse_id: 1,
  warehouse_name: "المخزن",
  status: "draft",
  order_date: "2026-12-01",
  created_at: "2026-12-01T10:00:00",
  total: "100.00",
  total_amount: "100.00",
  paid_amount: "0.00",
  payment_status: "unpaid",
  notes: null,
  items: [],
};

function smartDefault(path: string): unknown {
  const p = String(path);
  if (p === "/auth/me") return ADMIN;
  if (p.startsWith("/products")) return [PRODUCT];
  if (p.startsWith("/warehouses")) return [WAREHOUSE];
  if (p.startsWith("/branches") || p.includes("/branches")) return [{ id: 1, name: "الفرع الرئيسي", code: "B1", location: "القاهرة", is_active: true, company_id: 1 }];
  if (p.startsWith("/customers") || p.startsWith("/suppliers")) return [PARTY];
  if (p.startsWith("/safes") || p.startsWith("/banks")) return [{ id: 1, name: "الخزينة", code: "S1", balance: "100.00", is_active: true }];
  if (p.startsWith("/currencies")) return [{ id: 1, code: "EGP", name: "جنيه", rate: "1", is_active: true }];
  if (p.startsWith("/payment-categories")) return [{ id: 1, name: "مبيعات", kind: "receipt", requires_party: true, is_active: true }];
  if (p.startsWith("/reps")) return [{ id: 1, name: "مندوب", code: "R1", is_active: true, phone: null }];
  if (p.startsWith("/users")) return [{ id: 1, username: "boss", full_name: "مدير", role: "admin", is_active: true, permissions: ["*"] }];
  if (p.startsWith("/company/departments")) return [{ id: 1, name: "المبيعات", code: "D1", is_active: true }];
  if (p.startsWith("/company/employees")) return [{ id: 1, username: "boss", full_name: "مدير", is_active: true }];
  if (p.startsWith("/company")) return { id: 1, name: "شركتي", code: "CO", is_active: true, license_until: "2027-01-01" };
  if (p.startsWith("/platform/companies")) return [];
  if (p.startsWith("/boms")) {
    if (p.includes("/simulate") || p.includes("/rollup")) return { lines: [], total_cost: "0" };
    return [{ id: 1, product_id: 1, product_name: "منتج تجريبي", version: "1", output_qty: 1, is_active: true, items: [], total_cost: "0", created_at: "2026-12-01" }];
  }
  if (p.startsWith("/stock-transfers")) {
    if (p.includes("pending-count")) return { count: 0 };
    const one = { id: 1, code: "TR-1", from_warehouse_id: 1, from_warehouse_name: "المخزن", to_warehouse_id: 2, to_warehouse_name: "فرع", status: "draft", created_at: "2026-12-01", items: [] };
    return /\/stock-transfers\/\d+$/.test(p) ? one : [one];
  }
  if (p.startsWith("/stocktakes")) return [{ id: 1, code: "ST-1", warehouse_id: 1, warehouse_name: "المخزن", status: "draft", created_at: "2026-12-01", lines: [] }];
  if (p.startsWith("/qc/templates")) return [{ id: 1, name: "فحص", description: null, is_active: true, parameters: [] }];
  if (p.startsWith("/qc/products")) return { template_ids: [] };
  if (p.startsWith("/hr/analytics")) {
    return {
      attendance: { attendance_rate: 95, records: 20, late: 1, absent: 0 },
      leaves: { pending_requests: 1, approved_days_this_year: 4 },
      turnover: { rate: 5, terminated: 1, headcount: 20 },
      payroll: { last_run_period: "2026-11", slips: 20, net_total: "100000", advances_active: 1, advances_outstanding: "500" },
      recruiting: { applicants_by_stage: {}, open_postings: 2 },
      talent: { avg_score: 4.2, trainings: 3 },
    };
  }
  if (p.startsWith("/hr/summary")) return { employees: 20, active: 18 };
  if (p.startsWith("/hr/job-titles") || p.startsWith("/hr/grades")) return [];
  if (p.startsWith("/hr/review-cycles") || p.startsWith("/hr/performance-reviews") || p.startsWith("/hr/trainings") || p.startsWith("/hr/enrollments")) return [];
  if (p.startsWith("/hr/employees")) return [{ id: 1, code: "E1", full_name: "موظف", position: "محاسب", department_id: 1, department_name: "المالية", basic_salary: "5000", hire_date: "2026-01-01", is_active: true }];
  if (p.startsWith("/hr/departments")) return [{ id: 1, name: "المالية", is_active: true }];
  if (p.startsWith("/hr/leave-types")) return [{ id: 1, name: "سنوية", days_per_year: "20", is_active: true }];
  if (p.startsWith("/hr/payroll-runs")) return [{ id: 1, year: 2026, month: 1, status: "draft", created_at: "2026-12-01" }];
  if (p.startsWith("/hr/attendance")) return [{ id: 1, employee_id: 1, employee_name: "موظف", date: "2026-12-01", check_in: "09:00", check_out: "17:00", status: "present" }];
  if (p.startsWith("/hr/talent")) return [];
  if (p.startsWith("/hr/approval-limits")) return { limits: [], users: [] };
  if (p.startsWith("/hr/settings")) return {};
  if (p.startsWith("/eta/config")) return {};
  if (p.startsWith("/eta/queue")) return { pending: [], sent: [] };
  if (p.startsWith("/eta/archive") || p.startsWith("/eta/incoming") || p.startsWith("/eta/devices")) return [];
  if (p.startsWith("/eta/submissions")) return [];
  if (p.startsWith("/crm/leads")) return [{ id: 1, name: "قائد", company_name: "شركة", phone: "01000000000", email: null, source: "referral", stage: "new", expected_value: "1000", notes: null, rep_id: null, rep_name: null, created_at: "2026-12-01" }];
  if (p.startsWith("/crm/reports/funnel")) return { stages: [], open_pipeline_value: "0", win_rate_pct: 0, avg_won_value: "0", avg_days_to_win: 0 };
  if (p.startsWith("/crm/")) return [];
  if (p.startsWith("/sales-orders") || p.startsWith("/purchase-orders")) return [ORDER];
  if (p.startsWith("/returns") || p.includes("returns")) return [{ id: 1, kind: "sales", order_id: 1, party_id: 1, party_name: "عميل", warehouse_id: 1, total_amount: "10", refund_amount: "10", method: "cash", notes: null, created_at: "2026-12-01T10:00:00", items: [] }];
  if (p.startsWith("/reports/exec")) {
    return {
      generated_at: "2026-12-03T10:00:00",
      liquidity: { cash: 100, banks: 200, total: 300 },
      sales: { today: 50, yesterday: 40, today_delta_pct: 25, month: 500, prev_month: 400, month_delta_pct: 25 },
      profit: { month: 200, prev_month: 150, delta_pct: 33 },
      receivables: { overdue_amount: 100, overdue_customers: 2 },
      top_customers: [{ name: "عميل", orders: 3, total: 300 }],
      top_products: [{ sku: "P1", name: "منتج", quantity: 10, revenue: 300 }],
      alerts: { low_stock: 2 },
      budget: { year: 2026, month_budget: 1000, month_actual: 800, utilization_pct: 80 },
    };
  }
  if (p.startsWith("/reports/aging-comparative")) {
    return {
      kind: "customer",
      as_of: "2026-12-31",
      prev_as_of: "2026-11-30",
      rows: [{ party_id: 1, name: "عميل", current_total: 100, prev_total: 80, delta_pct: 25 }],
      total_current: 100,
      total_prev: 80,
      total_delta_pct: 25,
    };
  }
  if (p.startsWith("/reports/comparison")) {
    return { year: 2026, month: 12, month_label: "ديسمبر", rows: [{ item: "المبيعات", current: 100, previous: 80, prev_delta_pct: 25, same_month_last_year: 70, yoy_delta_pct: 42 }] };
  }
  if (p.startsWith("/reports/sales-summary")) return { orders: 1, total: "100", by_day: [], top_products: [], by_customer: [], by_cashier: [], by_product_supplier: [] };
  if (p.startsWith("/reports/inventory-valuation")) return [];
  if (p.startsWith("/reports/")) return [];
  if (p.startsWith("/doc-templates/types")) return { doc_types: {}, layouts: {} };
  if (p.startsWith("/doc-templates/assignments")) return [];
  if (p.startsWith("/doc-templates")) return [];
  if (p.startsWith("/notifications")) return { items: [], unread: 0, total: 0 };
  if (p.startsWith("/permissions/catalog")) return { modules: [], total: 0 };
  if (p.startsWith("/taxes/withholding/codes")) return [{ id: 1, name: "خصم", rate: "1", is_active: true }];
  if (p.startsWith("/taxes/withholding")) return { date_from: "", date_to: "", rows: [], by_code: [], by_supplier: [], total_withheld: "0" };
  if (p.startsWith("/taxes/vat-return")) return { date_from: "", date_to: "", output_vat: "0", input_vat: "0", net_payable: "0", sales_by_rate: [], monthly: [], taxable_sales_total: "0" };
  if (p.startsWith("/taxes/payroll-tax/settings")) return { personal_exemption: "0", wage_reduction_percent: "0", social_insurance_percent: "0", brackets: [] };
  if (p.startsWith("/taxes/payroll-tax/annual")) return { year: 2026, rows: [], total_tax: "0" };
  if (p.startsWith("/taxes")) return [];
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
    login: vi.fn().mockResolvedValue({ access_token: "t", refresh_token: "r" }),
    download: (...a: unknown[]) => download(...a),
    printPdf: vi.fn().mockResolvedValue(undefined),
    fetchBlob: vi.fn().mockResolvedValue(new Blob(["%PDF"], { type: "application/pdf" })),
    saveFullName: vi.fn(),
    getFullName: () => "",
  },
  qs: () => "",
  getToken: () => "forms-token",
  setToken: vi.fn(),
  setUnauthorizedHandler: vi.fn(),
  setLicenseExpiredHandler: vi.fn(),
}));

beforeAll(() => {
  (URL as unknown as { createObjectURL?: unknown }).createObjectURL ??= () => "blob:forms";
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
  post.mockImplementation((path: string) =>
    Promise.resolve(
      String(path).includes("/stock-transfers")
        ? { id: 1, code: "TR-1", status: "pending", created_at: "2026-12-01", items: [], from_warehouse_name: "المخزن", to_warehouse_name: "فرع" }
        : {},
    ),
  );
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

const flush = (ms = 25) => new Promise((r) => setTimeout(r, ms));

function visibleButtons(): HTMLButtonElement[] {
  // الصفحات تُرسم مباشرة بلا Layout، فلا يوجد .content — نستبعد القائمة الجانبية فقط.
  return Array.from(document.querySelectorAll("button")).filter((b) => !b.closest(".sidebar"));
}

function buttonBy(re: RegExp): HTMLButtonElement | undefined {
  return visibleButtons().find((b) => {
    const text = `${b.getAttribute("aria-label") ?? ""} ${b.getAttribute("title") ?? ""} ${b.textContent ?? ""}`.replace(/\s+/g, " ").trim();
    return re.test(text);
  });
}

function fillAndSubmit(): boolean {
  const dialog = (document.querySelector('[role="dialog"]') as HTMLElement | null) ?? document.body;
  dialog.querySelectorAll("input").forEach((raw) => {
    const el = raw as HTMLInputElement;
    if (el.disabled || el.readOnly || ["checkbox", "radio", "file", "hidden"].includes(el.type)) return;
    if (el.value) return;
    const value =
      el.type === "number" ? "2" :
        el.type === "date" ? "2026-12-10" :
          el.type === "email" ? "test@example.com" :
            el.type === "password" ? "strong-password-123" :
              el.type === "tel" ? "01000000000" : "اختبار";
    fireEvent.change(el, { target: { value } });
  });
  dialog.querySelectorAll("select").forEach((raw) => {
    const el = raw as HTMLSelectElement;
    const opt = Array.from(el.options).find((o) => o.value !== "" && !o.disabled);
    if (opt) fireEvent.change(el, { target: { value: opt.value } });
  });
  dialog.querySelectorAll("textarea").forEach((raw) => {
    fireEvent.change(raw, { target: { value: "ملاحظة اختبار" } });
  });
  const form = dialog.querySelector("form");
  if (!form) return false;
  fireEvent.submit(form);
  return true;
}

/** يفتح نموذج «جديد» إن وُجد، يملؤه ويرسله، ثم يجرب أزرار الصف الأول. */
async function exercisePage() {
  await waitFor(() => expect(document.body.textContent!.length).toBeGreaterThan(0), { timeout: 3000 });
  await flush(40);

  // مسح كل التبويبات/التبديلات في الصفحة لتنفيذ أجسامها.
  const tabSelector = '[role="tab"], .tabs button, .tab, .crm-view-tabs button, .ls-tabs button, [aria-selected]';
  const tabKeys = new Set<string>();
  for (let round = 0; round < 3; round += 1) {
    const tabs = Array.from(document.querySelectorAll(tabSelector)).filter((el) => {
      const text = (el.textContent ?? "").replace(/\s+/g, " ").trim();
      if (!text || tabKeys.has(text) || (el as HTMLButtonElement).disabled) return false;
      if (/حذف|خروج/.test(text)) return false;
      return !el.closest('[role="dialog"]');
    });
    if (tabs.length === 0) break;
    for (const tab of tabs) {
      const text = (tab.textContent ?? "").replace(/\s+/g, " ").trim();
      tabKeys.add(text);
      try {
        fireEvent.click(tab);
      } catch {
        // بعض التبويبات تفترض سياقًا خارجيًا.
      }
      await flush(15);
    }
  }

  // نفتح كل نماذج «جديد/إضافة/إنشاء» في الصفحة واحدًا تلو الآخر (لا الأول فقط).
  const opened = new Set<string>();
  for (let attempt = 0; attempt < 6; attempt += 1) {
    const candidates = visibleButtons().filter((b) => {
      const text = `${b.getAttribute("aria-label") ?? ""} ${b.getAttribute("title") ?? ""} ${b.textContent ?? ""}`.replace(/\s+/g, " ").trim();
      if (!/^\+|\+ |جديد|إضافة|إنشاء|نموذج فحص/.test(text)) return false;
      if (/حذف|إلغاء|مسح|تفريغ|استيراد من|تصدير/.test(text)) return false;
      return !opened.has(text) && !b.disabled && !b.closest('[role="dialog"]');
    });
    const opener = candidates[0];
    if (!opener) break;
    opened.add(`${opener.getAttribute("aria-label") ?? ""} ${opener.getAttribute("title") ?? ""} ${opener.textContent ?? ""}`.replace(/\s+/g, " ").trim());
    fireEvent.click(opener);
    await flush(30);
    fillAndSubmit();
    await flush(40);
    // إغلاق أي نافذة بقيت مفتوحة
    const closer = document.querySelector('[role="dialog"] button[aria-label="إغلاق"], [role="dialog"] .modal-close, [role="dialog"] button.btn');
    if (closer && /إلغاء|✕|×|إغلاق/.test(closer.textContent ?? "")) {
      fireEvent.click(closer as HTMLElement);
      await flush(20);
    }
  }

  // أزرار العرض/التعديل/الطباعة في أول صف — تفتح نوافذ التفاصيل
  for (const re of [/عرض|تفاصيل|معاينة/, /تعديل/]) {
    const btn = visibleButtons().find((b) => {
      const text = `${b.getAttribute("aria-label") ?? ""} ${b.getAttribute("title") ?? ""} ${b.className}`;
      return re.test(text) && !b.disabled;
    });
    if (btn) {
      fireEvent.click(btn);
      await flush(35);
      const close = document.querySelector('[role="dialog"] button[aria-label], [role="dialog"] .modal-close') as HTMLElement | null;
      if (close) fireEvent.click(close);
      await flush(15);
    }
  }
}

const CASES: Array<[string, ReactNode]> = [
  ["Products", <Products />],
  ["Transfers", <Transfers />],
  ["Boms", <Boms />],
  ["Users", <Users />],
  ["Warehouses", <Warehouses />],
  ["Suppliers", <Suppliers />],
  ["Customers", <Customers />],
  ["Stocktakes", <Stocktakes />],
  ["SalesReps", <SalesReps />],
  ["Quality", <Quality />],
  ["Budgets", <Budgets />],
  ["Permissions", <Permissions />],
  ["DocTemplates", <DocTemplatesPage />],
  ["IncomingStock", <IncomingStock />],
  ["OutgoingStock", <OutgoingStock />],
  ["ReportsSales", <ReportsSales />],
  ["ReportsInventory", <ReportsInventory />],
  ["ReportsAnalytics", <ReportsAnalytics />],
  ["Taxes", <Taxes />],
  ["CompanyAdmin", <CompanyAdmin />],
  ["CompanyAdminPlatform", <CompanyAdmin platform />],
  ["HrEmployees", <HrEmployees />],
  ["HrPayroll", <HrPayrollPage />],
  ["HrAttendance", <HrAttendancePage />],
  ["HrTalent", <HrTalentPage />],
  ["HrSettings", <HrSettings />],
  ["Eta", <Eta />],
  ["Crm", <Crm />],
  ["Returns", <Returns />],
  ["Pos", <Pos />],
];

describe.each(CASES)("Form exercise %s", (_name, ui) => {
  it("يفتح النماذج ويملؤها ويرسلها بلا انهيار", async () => {
    wrap(ui);
    await exercisePage();
    expect(document.body.textContent!.length).toBeGreaterThan(0);
  });
});

describe("POS sale flow", () => {
  it("يبدأ فاتورة، يختار المخزن والخزينة، يضيف صنفًا ويحفظ", async () => {
    post.mockImplementation((path: string) =>
      Promise.resolve(String(path).includes("/pos/checkout")
        ? {
          order_id: 1,
          document_type: "invoice",
          customer_name: "عميل نقدي",
          warehouse_name: "المخزن الرئيسي",
          total: "15.00",
          paid: "15.00",
          change: "0.00",
          balance_due: "0.00",
          items: [{ product_name: "منتج تجريبي", quantity: 1, unit_price: "15.00", total: "15.00" }],
        }
        : {}),
    );
    const { container } = wrap(<Pos />);
    await flush(60);

    fireEvent.click(buttonBy(/إضافة فاتورة بيع جديدة/)!);
    await flush(40);

    // اختيار المخزن من قائمة تحوي خيار «— اختر المخزن —»
    const whSelect = Array.from(container.querySelectorAll("select")).find((s) =>
      Array.from(s.options).some((o) => /اختر المخزن/.test(o.textContent ?? "")),
    ) as HTMLSelectElement | undefined;
    if (whSelect) {
      fireEvent.change(whSelect, { target: { value: "1" } });
      await flush(30);
    }
    const safeSelect = container.querySelector('select[aria-label="اسم الخزينة"]') as HTMLSelectElement | null;
    if (safeSelect) fireEvent.change(safeSelect, { target: { value: "1" } });

    const search = container.querySelector('input[aria-label="بحث عن منتج"]') as HTMLInputElement | null;
    expect(search).toBeTruthy();
    fireEvent.change(search!, { target: { value: "منتج" } });
    await flush(350);

    const hit = buttonBy(/منتج تجريبي/);
    if (hit) {
      fireEvent.click(hit);
      await flush(60);
    }

    const paid = Array.from(container.querySelectorAll("input")).find((i) => /المستلم|amountReceived/.test(i.getAttribute("aria-label") ?? "")) as HTMLInputElement | undefined;
    if (paid) fireEvent.change(paid, { target: { value: "15" } });
    await flush(30);

    const save = buttonBy(/حفظ وطباعة الفاتورة/);
    expect(save).toBeTruthy();
    fireEvent.click(save!);
    await flush(120);

    expect(post).toHaveBeenCalledWith("/pos/checkout", expect.objectContaining({ items: expect.any(Array) }));
  });
});
