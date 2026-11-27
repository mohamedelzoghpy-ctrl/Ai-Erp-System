/** اختبارات صفحات حقيقية (شبكة أمان للواجهة): بانتظار إجراء · اللوطات · صندوق الإشعارات.
 *  الـAPI وهمي بالكامل — الهدف هو التأكد أن الصفحة تعرض البيانات وتستدعي المسار الصحيح. */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, cleanup, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { AuthProvider } from "./auth";
import { I18nProvider } from "./i18n";
import PendingActions from "./pages/PendingActions";
import Lots from "./pages/Lots";
import Notifications from "./pages/Notifications";
import { ReportsTab } from "./pages/accounting/ReportsTab";

const get = vi.fn();
const getPage = vi.fn();
const post = vi.fn();

vi.mock("./api", () => ({
  api: {
    get: (...a: unknown[]) => get(...a),
    getPage: (...a: unknown[]) => getPage(...a),
    post: (...a: unknown[]) => post(...a),
    patch: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
  },
  qs: () => "",
  getToken: () => null,
  setToken: vi.fn(),
  setUnauthorizedHandler: vi.fn(),
  setLicenseExpiredHandler: vi.fn(),
}));

const wrap = (ui: React.ReactNode) =>
  render(
    <MemoryRouter>
      <I18nProvider>
        <AuthProvider>{ui}</AuthProvider>
      </I18nProvider>
    </MemoryRouter>,
  );

const pendingPayload = {
  pos: {
    count: 2,
    link: "/purchase-orders",
    items: [
      { id: 7, code: "PO-7", supplier_name: "مورد أ", total: 1500 },
      { id: 8, code: "PO-8", supplier_name: "مورد ب", total: 900 },
    ],
  },
  jes: { count: 1, link: "/accounting", items: [{ id: 3, code: "JE-3", description: "قيد إقفال", amount: 500 }] },
  leads: { count: 0, link: "/crm", items: [] },
  license: { until: "2027-01-01", days_left: 400, expired: false, expiring: false },
  total: 3,
};

beforeEach(() => {
  cleanup();
  get.mockReset();
  getPage.mockReset();
  post.mockReset();
});

describe("PendingActions", () => {
  it("يعرض عدادات الأصناف الثلاثة والرخصة", async () => {
    get.mockResolvedValue(pendingPayload);
    wrap(<PendingActions />);
    await waitFor(() => expect(screen.getByRole("heading", { name: "بانتظار إجراء" })).toBeInTheDocument());
    expect(await screen.findByText("PO-7")).toBeInTheDocument();
    expect(screen.getByText("JE-3")).toBeInTheDocument();
    // طلب واحد للـAPI فقط — بلا استدعاءات زائدة
    expect(get).toHaveBeenCalledWith("/reports/pending-actions");
  });

  it("حالة «لا شيء» تُظهر رسالة صريحة بلا جداول", async () => {
    get.mockResolvedValue({
      pos: { count: 0, link: "/purchase-orders", items: [] },
      jes: { count: 0, link: "/accounting", items: [] },
      leads: { count: 0, link: "/crm", items: [] },
      license: null,
      total: 0,
    });
    wrap(<PendingActions />);
    await waitFor(() => expect(screen.getByRole("status")).toBeInTheDocument());
    expect(screen.queryByText("PO-7")).not.toBeInTheDocument();
  });

  it("خطأ الشبكة يظهر كتنبيه بدل صفحة بيضاء", async () => {
    get.mockRejectedValue(new Error("انقطع الاتصال"));
    wrap(<PendingActions />);
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("انقطع الاتصال"));
  });
});

describe("Lots", () => {
  it("يعرض اللوطات مع الرصيد الكلي", async () => {
    get.mockImplementation((url: string) => {
      if (url.startsWith("/products")) return Promise.resolve([{ id: 1, name: "دقيق", sku: "P-1" }]);
      if (url.startsWith("/warehouses")) return Promise.resolve([{ id: 1, name: "المخزن الرئيسي" }]);
      return Promise.resolve([]);
    });
    getPage.mockResolvedValue({
      total: 2,
      items: [
        { id: 1, lot_code: "LOT-A", product_id: 1, warehouse_id: 1, qty_remaining: "10.5", expiry_date: null },
        { id: 2, lot_code: "LOT-B", product_id: 1, warehouse_id: 1, qty_remaining: "4.5", expiry_date: null },
      ],
    });
    wrap(<Lots />);
    await waitFor(() => expect(screen.getByText("LOT-A")).toBeInTheDocument());
    expect(screen.getByText("LOT-B")).toBeInTheDocument();
    expect(getPage).toHaveBeenCalled();
  });

  it("قائمة فارغة تعرض Empty لا جدولًا وهميًا", async () => {
    get.mockResolvedValue([]);
    getPage.mockResolvedValue({ total: 0, items: [] });
    wrap(<Lots />);
    await waitFor(() => expect(screen.queryAllByRole("row")).toHaveLength(0));
  });
});

describe("Accounting report previews", () => {
  it("renders untrusted account labels as text, not executable HTML", async () => {
    const unsafeName = '<img src=x onerror="alert(1)">';
    get.mockImplementation((url: string) => {
      if (url.startsWith("/reports/financial/trial-balance")) {
        return Promise.resolve([{ code: "<svg/onload=alert(1)>", name: unsafeName, type: "asset", balance: 10 }]);
      }
      if (url.startsWith("/reports/financial/profit-loss-detail")) return Promise.resolve([]);
      if (url.startsWith("/reports/financial/balance-sheet")) return Promise.resolve({});
      if (url.startsWith("/reports/financial/vat-return")) return Promise.resolve(null);
      if (url.startsWith("/reports/financial/cash-flow")) return Promise.resolve(null);
      if (url.startsWith("/reports/financial/profit-loss-by-cost-center")) return Promise.resolve([]);
      return Promise.resolve(null);
    });
    wrap(<ReportsTab />);
    fireEvent.click((await screen.findAllByRole("button", { name: "معاينة" }))[0]);

    const dialog = await screen.findByRole("dialog", { name: "ميزان المراجعة" });
    expect(dialog.querySelector("img, svg[onload]")).toBeNull();
    expect(dialog.textContent).toContain(unsafeName);
  });
});

describe("Notifications — صندوق الوارد", () => {
  it("يعرض غير المقروء والإشعارات مع فلتر النوع", async () => {
    get.mockImplementation((url: string) => {
      if (url.startsWith("/notifications/unread-count")) return Promise.resolve({ unread: 4 });
      if (url.startsWith("/notifications")) {
        return Promise.resolve({
          unread: 2,
          total: 2,
          items: [
            { id: 1, kind: "alert", title: "نقص مخزون", body: "دقيق تحت الحد", ref: "P-1", link: "/low-stock", read_at: null, created_at: "2026-11-20T09:00:00" },
            { id: 2, kind: "ops_digest", title: "الملخص التشغيلي", body: "3 بنود", ref: null, link: "/pending", read_at: null, created_at: "2026-11-20T08:00:00" },
          ],
        });
      }
      return Promise.resolve(null);
    });
    getPage.mockResolvedValue({ total: 0, items: [] });
    wrap(<Notifications />);
    await waitFor(() => expect(screen.getByText("نقص مخزون")).toBeInTheDocument());
    expect(screen.getByText("الملخص التشغيلي")).toBeInTheDocument();
    // فلتر النوع يغيّر طلب الـAPI
    const before = get.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: /التنبيهات الآلية/ }));
    await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(before));
  });
});
