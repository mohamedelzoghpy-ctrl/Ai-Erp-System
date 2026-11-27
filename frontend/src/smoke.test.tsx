/** فحص رسم شامل (Smoke): التطبيق الحقيقي كاملًا على كل مسار —
 *  أي صفحة تنهار عند الرسم تُكتشف هنا فورًا بصفتها، وصفر أخطاء كونسول مسموح. */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, cleanup, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import App from "./App";
import { AuthProvider } from "./auth";
import { I18nProvider } from "./i18n";

const get = vi.fn();
const getPage = vi.fn();

/** كائن متكيف: أي وصول لخاصية يعيد نسخة منه (تعمل كمصفوفة فارغة وكائن صفري) —
 *  يغطي كل عقود البيانات المتوقعة في فحص الرسم دون صيانة شكل لكل مسار. */
function makeUniversal(): unknown {
  const ARR = [] as unknown[];
  const target = function hybrid() {} as unknown as Record<PropertyKey, unknown>;
  const handler: ProxyHandler<Record<PropertyKey, unknown>> = {
    get(_t, prop) {
      if (prop === Symbol.iterator) return ARR[Symbol.iterator].bind(ARR);
      if (prop === Symbol.toPrimitive) return (_hint: string) => 0;
      if (prop === "length") return 0;
      if (prop === "then") return undefined; // يمنع الاعتبار وعدًا معلقًا
      if (typeof prop === "symbol") return undefined;
      if (["map", "filter", "forEach", "some", "every", "find", "reduce", "includes", "indexOf", "slice", "join", "concat"].includes(prop as string)) {
        return ARR[prop as "map"].bind(ARR);
      }
      return universal;
    },
  };
  const universal = new Proxy(target, handler) as unknown;
  return universal;
}

const universal = makeUniversal();

function smartDefault(path: string): unknown {
  // نقاط تحتاج أشكالًا حرفية (حقول تُقرأ بأسماء ثابتة أو تُرسل للعرض كنص)
  if (path === "/auth/me") {
    return { id: 1, username: "boss", full_name: "مدير النظام", role: "admin", permissions: ["*"], is_platform_admin: true, active_company_id: 1 };
  }
  if (path === "/doc-templates/types") return { doc_types: {}, layouts: {} };
  if (path === "/doc-templates/assignments") return [];
  if (path.startsWith("/notifications/prefs")) return {};
  if (path.startsWith("/notifications")) return { items: [], unread: 0, total: 0 };
  if (path.startsWith("/auth/companies")) return [];
  if (path.startsWith("/permissions/catalog")) return { modules: [], total: 0 };
  // شكل حرفي صريح: AdvancesCard يقرأ limits/users بأسماء ثابتة
  if (path.startsWith("/hr/approval-limits")) {
    return { limits: [], users: [{ id: 99, username: "smoke-user" }] };
  }
  return universal;
}

vi.mock("./api", () => ({
  api: {
    get: (...a: unknown[]) => get(...a),
    getPage: (...a: unknown[]) => getPage(...a),
    post: vi.fn().mockResolvedValue({}),
    patch: vi.fn().mockResolvedValue({}),
    put: vi.fn().mockResolvedValue({}),
    delete: vi.fn().mockResolvedValue(undefined),
    del: vi.fn().mockResolvedValue(undefined),
    login: vi.fn().mockResolvedValue({ access_token: "t", refresh_token: "r" }),
    download: vi.fn().mockResolvedValue("/tmp/x"),
    printPdf: vi.fn().mockResolvedValue(undefined),
    fetchBlob: vi.fn().mockResolvedValue(new Blob(["%PDF"], { type: "application/pdf" })),
    saveFullName: vi.fn(),
    getFullName: () => "",
  },
  qs: () => "",
  getToken: () => "smoke-token",
  setToken: vi.fn(),
  setUnauthorizedHandler: vi.fn(),
  setLicenseExpiredHandler: vi.fn(),
}));

const ROUTES = [
  "/products", "/warehouse-balances", "/incoming-stock", "/outgoing-stock", "/low-stock", "/eta", "/price-lists", "/warehouses",
  "/lots", "/quality", "/suppliers", "/customers",
  "/data-io/customers", "/data-io/suppliers", "/data-io/warehouses",
  "/purchase-orders", "/sales-orders", "/pos", "/transfers", "/stocktakes",
  "/boms", "/mrp", "/production-orders", "/production-reports", "/work-centers", "/production-floor",
  "/sales-reps", "/crm", "/hr", "/hr/employees", "/hr/attendance", "/hr/leaves",
  "/hr/payroll", "/hr/settings", "/hr/talent", "/hr/me",
  "/returns", "/sales-returns", "/purchase-returns", "/payments",
  "/accounting", "/chart-of-accounts", "/reports", "/reports/sales", "/reports/exec",
  "/pending-actions", "/notifications", "/reports/profit", "/reports/purchases",
  "/reports/inventory", "/reports/analytics", "/reports/receivables", "/reports/payables",
  "/taxes", "/budgets", "/audit", "/error-logs", "/users", "/permissions",
  "/doc-templates",
];

let consoleErrors: string[] = [];

beforeEach(() => {
  cleanup();
  get.mockReset();
  getPage.mockReset();
  consoleErrors = [];
  get.mockImplementation((path: string) => Promise.resolve(smartDefault(String(path))));
  getPage.mockImplementation((path: string) => Promise.resolve({ items: smartDefault(String(path)), total: 0 }));
  vi.spyOn(console, "error").mockImplementation((...args: unknown[]) => {
    consoleErrors.push(args.map((a) => String(a)).join(" "));
  });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe.each(ROUTES)("Smoke %s", (route) => {
  it("يرسم بلا انهيار وبلا أخطاء كونسول", async () => {
    render(
      <MemoryRouter initialEntries={[route]}>
        <I18nProvider>
          <AuthProvider>
            <App />
          </AuthProvider>
        </I18nProvider>
      </MemoryRouter>,
    );
    // مهلة رسم + تحميل الأجزاء الكسولة — أي انهيار سيظهر في consoleErrors
    await waitFor(() => expect(document.body.textContent!.length).toBeGreaterThan(0), { timeout: 1500 });
    await new Promise((r) => setTimeout(r, 350));
    const fatal = consoleErrors.filter(
      (e) => !e.includes("Warning:") && !e.includes("act(") && !e.includes("deprecated"),
    );
    expect(fatal, `الصفحة ${route} أنتجت أخطاء:\n${fatal.join("\n")}`).toHaveLength(0);
  });
});
