/** اختبار إخفاء أقسام القائمة الجانبية بسحب كود nav.<section>.view
 *  (hidden_nav_sections القادمة من /auth/me — الإخفاء عرضي فقط ولا يحجب أي API). */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { AuthProvider } from "./auth";
import { I18nProvider } from "./i18n";
import Layout from "./Layout";

const get = vi.fn();

vi.mock("./api", () => ({
  api: {
    get: (...a: unknown[]) => get(...a),
    getPage: vi.fn(),
    post: vi.fn(),
    patch: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
    login: vi.fn(),
  },
  qs: () => "",
  getToken: () => "test-token",
  setToken: vi.fn(),
  setUnauthorizedHandler: vi.fn(),
  setLicenseExpiredHandler: vi.fn(),
}));

const meBase = {
  id: 1,
  username: "navstaff",
  full_name: "موظف الأقسام",
  role: "staff",
  is_active: true,
  is_platform_admin: false,
  created_at: "2026-01-01T00:00:00Z",
  permissions: ["inventory.product.view", "sales.pos.use", "purchasing.supplier.view"],
};

function renderLayout(hidden: string[]) {
  get.mockImplementation((url: string) => {
    if (url === "/auth/me") return Promise.resolve({ ...meBase, hidden_nav_sections: hidden });
    if (url === "/auth/companies") return Promise.resolve([]);
    if (url === "/stock-transfers/pending-count") return Promise.resolve({ count: 0 });
    return Promise.resolve([]);
  });
  return render(
    <MemoryRouter initialEntries={["/products"]}>
      <I18nProvider>
        <AuthProvider>
          <Layout />
        </AuthProvider>
      </I18nProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  cleanup();
  get.mockReset();
});

describe("إخفاء أقسام القائمة الجانبية", () => {
  it("يظهر القسم افتراضياً — لا شيء مخفي بلا سحب", async () => {
    renderLayout([]);
    await waitFor(() => expect(screen.getByText("المخزون")).toBeTruthy());
  });

  it("سحب كود القسم يخفي القسم كاملاً — وبقية الأقسام كما هي", async () => {
    renderLayout(["inv"]);
    await waitFor(() => expect(screen.getByText("المشتريات")).toBeTruthy());
    expect(screen.queryByText("المخزون")).toBeNull();
  });

  it("القائمة والبحث السريع من نفس المصدر المفلتر", async () => {
    renderLayout(["inv", "reports"]);
    await waitFor(() => expect(screen.getByText("المشتريات")).toBeTruthy());
    expect(screen.queryByText("المخزون")).toBeNull();
    expect(screen.queryByText("التقارير")).toBeNull();
  });
});
