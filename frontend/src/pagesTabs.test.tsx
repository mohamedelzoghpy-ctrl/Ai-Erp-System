/** اختبارات تبويبات ووحدات: تفتح كل تبويب/عرض في الوحدات الكبيرة صراحةً
 *  حتى تُنفَّذ مسارات الرسم والجلب الخاصة بكل تبويب (لا الحالة الأولى فقط). */
import { describe, it, expect, vi, beforeEach, afterEach, beforeAll } from "vitest";
import { render, screen, cleanup, waitFor, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { AuthProvider } from "./auth";
import { I18nProvider } from "./i18n";
import Accounting from "./pages/Accounting";
import Eta from "./pages/Eta";
import { Taxes } from "./pages/Taxes";
import ProductionOrders from "./pages/ProductionOrders";
import Crm from "./pages/Crm";
import LowStock from "./pages/LowStock";
import Returns from "./pages/Returns";
import { PurchaseOrders, SalesOrders } from "./pages/Orders";

const get = vi.fn();
const getPage = vi.fn();

let universal: unknown;
function makeHybrid(): unknown {
  const rows: unknown[] = [];
  const target = function hybrid() {} as unknown as Record<PropertyKey, unknown>;
  const handler: ProxyHandler<Record<PropertyKey, unknown>> = {
    get(_t, prop) {
      if (prop === Symbol.iterator) return rows[Symbol.iterator].bind(rows);
      if (prop === Symbol.toPrimitive) return () => 0;
      if (prop === "length") return rows.length;
      if (prop === "then") return undefined;
      if (prop === "toString") return () => "";
      if (prop === "valueOf") return () => 0;
      if (typeof prop === "symbol") return undefined;
      if (
        ["map", "filter", "forEach", "some", "every", "find", "reduce", "flatMap", "slice", "join", "includes", "indexOf", "concat"].includes(
          prop as string,
        )
      ) {
        return (rows as unknown as Record<string, (...a: unknown[]) => unknown>)[prop as string].bind(rows);
      }
      return universal;
    },
    apply() {
      return universal;
    },
  };
  universal = new Proxy(target, handler);
  rows.push(universal);
  return universal;
}

const hybrid = makeHybrid();

function smartDefault(path: string): unknown {
  if (path.startsWith("/production-orders/planning/week")) return [{order_id:1,code:"WO-1",start:"2026-12-24T08:00",end:"2026-12-24T09:00",minutes:60,resource:"Machine A",operation:"Cut",shift:"Morning"}];
  if (path === "/auth/me") {
    return {
      id: 1,
      username: "boss",
      full_name: "مدير النظام",
      role: "admin",
      permissions: ["*"],
      is_platform_admin: true,
      active_company_id: 1,
      hidden_nav_sections: [],
    };
  }
  if (path === "/doc-templates/types") return { doc_types: {}, layouts: {} };
  if (path === "/doc-templates/assignments") return [];
  if (path.startsWith("/notifications/prefs")) return {};
  if (path.startsWith("/notifications")) return { items: [], unread: 0, total: 0 };
  if (path.startsWith("/auth/companies")) return [];
  if (path.startsWith("/permissions/catalog")) return { modules: [], total: 0 };
  if (path.startsWith("/hr/approval-limits")) return { limits: [], users: [] };
  if (path.startsWith("/stock-transfers/pending-count")) return { count: 0 };
  if (path.startsWith("/eta/config")) return {};
  if (path.startsWith("/eta/queue")) return { pending: [], sent: [] };
  if (path.startsWith("/eta/archive")) {
    return [{
      id: 1,
      source: "outgoing",
      document_type: "I",
      internal_id: "INV-1",
      total_amount: "100.00",
      status: "valid",
      archived_at: "2026-12-01T10:00:00",
    }];
  }
  if (path.startsWith("/eta/incoming") || path.startsWith("/eta/devices")) return [];
  if (path.startsWith("/eta/submissions")) {
    return [{
      id: 1,
      order_id: 1,
      status: "valid",
      status_checked_at: "2026-12-01T10:00:00",
      submitted_at: "2026-12-01T09:00:00",
      uuid: "eta-uuid-1",
      invoice_number: "INV-1",
    }];
  }
  if (path.startsWith("/purchase-orders") || path.startsWith("/sales-orders")) {
    return [{
      id: 1,
      code: "ORD-1",
      supplier_id: 1,
      supplier_name: "مورد تجريبي",
      customer_id: 1,
      customer_name: "عميل تجريبي",
      warehouse_id: 1,
      warehouse_name: "المخزن الرئيسي",
      status: "draft",
      order_date: "2026-12-01",
      created_at: "2026-12-01T10:00:00",
      total: "100.00",
      total_amount: "100.00",
      paid_amount: "0.00",
      payment_status: "unpaid",
      notes: null,
      items: [],
    }];
  }
  return hybrid;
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
  getToken: () => "tabs-token",
  setToken: vi.fn(),
  setUnauthorizedHandler: vi.fn(),
  setLicenseExpiredHandler: vi.fn(),
}));

beforeAll(() => {
  (URL as unknown as { createObjectURL?: unknown }).createObjectURL ??= () => "blob:tabs-preview";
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
  get.mockImplementation((path: string) => Promise.resolve(smartDefault(String(path))));
  getPage.mockImplementation((path: string) => Promise.resolve({ items: smartDefault(String(path)), total: 0 }));
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const wrap = (ui: React.ReactNode) =>
  render(
    <MemoryRouter>
      <I18nProvider>
        <AuthProvider>{ui}</AuthProvider>
      </I18nProvider>
    </MemoryRouter>,
  );

async function clickLabels(labels: Array<string | RegExp>) {
  for (const label of labels) {
    // تبويبات كثيرة تستخدم role="tab" فلا يجدها getAllByRole("button") — نجمع كل <button>.
    const buttons = Array.from(document.querySelectorAll("button"));
    const button = buttons.find((b) => {
      const text = (b.textContent ?? "").replace(/\s+/g, " ").trim();
      return typeof label === "string" ? text.includes(label) : label.test(text);
    });
    expect(button, `لم يُعثر على زر ${String(label)} — المتاح: ${buttons.map((b) => b.textContent).join(" | ")}`).toBeTruthy();
    fireEvent.click(button!);
    await waitFor(() => expect(document.body.textContent!.length).toBeGreaterThan(0));
    await new Promise((r) => setTimeout(r, 25));
  }
}

describe("Accounting tabs", () => {
  it("يفتح التبويبات العشرة كلها", async () => {
    wrap(<Accounting />);
    await clickLabels([
      "شجرة الحسابات",
      "القيود",
      "دفتر الأستاذ",
      "مراكز التكلفة",
      "السنوات المالية",
      "الأصول",
      "التقارير",
      "مطابقة الأرصدة",
      "قيود متكررة",
      "مطابقة بنكية",
    ]);
  });
});

describe("Eta tabs", () => {
  it("يفتح تبويبات الفاتورة الإلكترونية الخمسة", async () => {
    wrap(<Eta />);
    await clickLabels(["فواتير البيع", "الحالات والسجل", "الأرشيف", "مشتريات واردة", "الإعداد"]);
  });
});

describe("Taxes tabs", () => {
  it("يفتح تبويبات الضرائب الثلاثة", async () => {
    wrap(<Taxes />);
    await clickLabels(["ضريبة القيمة المضافة", "الخصم والإضافة", "ضريبة كسب العمل"]);
  });
});

describe("Production orders views", () => {
  it("يفتح الأوامر والجدولة وأرضية التشغيل", async () => {
    wrap(<ProductionOrders />);
    await clickLabels(["الأوامر", "الجدولة", "أرضية التشغيل"]);
  });
});

describe("CRM views", () => {
  it("يفتح خط البيع والجدول والتحليلات والمهام", async () => {
    wrap(<Crm />);
    await clickLabels(["خط البيع", "جدول", "تحليلات", "المهام"]);
  });
});

describe("Low stock tabs", () => {
  it("يفتح التنبيهات والتنبؤ", async () => {
    wrap(<LowStock />);
    await clickLabels(["تنبيهات نقص المخزون الحالية", "التنبؤ الذكي"]);
  });
});

describe("Returns tabs", () => {
  it("يفتح مرتجعات المبيعات والمشتريات", async () => {
    wrap(<Returns />);
    const tabs = screen.getAllByRole("tab");
    expect(tabs.length).toBeGreaterThanOrEqual(2);
    for (const tab of tabs) {
      fireEvent.click(tab);
      await new Promise((r) => setTimeout(r, 25));
    }
  });
});

describe("Orders screens", () => {
  it("يفتح شاشة أوامر الشراء ويفتح نموذج فاتورة جديدة", async () => {
    wrap(<PurchaseOrders />);
    await waitFor(() => expect(screen.getAllByRole("button").length).toBeGreaterThan(0));
    await clickLabels([/جديدة|جديد/]);
  });

  it("يفتح شاشة مسودات المبيعات ويفتح نموذج مسودة جديدة", async () => {
    wrap(<SalesOrders />);
    await waitFor(() => expect(screen.getAllByRole("button").length).toBeGreaterThan(0));
    await clickLabels([/جديدة|جديد/]);
  });
});
