/** اختبارات الورديات واختيار الشركة ومُبلّغ الأخطاء — ملفات كانت بلا تغطية. */
import { describe, it, expect, vi, beforeEach, afterEach, beforeAll } from "vitest";
import { render, cleanup, waitFor, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import type { ReactNode } from "react";
import { AuthProvider } from "./auth";
import { I18nProvider } from "./i18n";
import Shifts, { ShiftBar } from "./pages/Shifts";
import SwitchCompany from "./pages/SwitchCompany";
import { initErrorReporting } from "./errlog";

const get = vi.fn();
const getPage = vi.fn();
const post = vi.fn();
const del = vi.fn();
const download = vi.fn().mockResolvedValue("/tmp/shift.pdf");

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

const SHIFT = {
  id: 7,
  username: "cashier",
  status: "open",
  opened_at: "2026-12-03T08:00:00",
  closed_at: null,
  opening_cash: "100.00",
  cash_in: "250.00",
  cash_out: "50.00",
  cash_refunds_in: "0.00",
  cash_refunds_out: "10.00",
  other_methods_in: "30.00",
  expected_cash: "290.00",
  counted_cash: null,
  difference: null,
  is_stale: false,
  notes: null,
};

vi.mock("./api", () => ({
  api: {
    get: (...a: unknown[]) => get(...a),
    getPage: (...a: unknown[]) => getPage(...a),
    post: (...a: unknown[]) => post(...a),
    patch: () => vi.fn()(),
    put: () => vi.fn()(),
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
  getToken: () => "shifts-token",
  setToken: vi.fn(),
  setUnauthorizedHandler: vi.fn(),
  setLicenseExpiredHandler: vi.fn(),
}));

beforeAll(() => {
  window.open = vi.fn() as unknown as typeof window.open;
  window.print = vi.fn();
  vi.spyOn(window, "confirm").mockReturnValue(true);
  vi.spyOn(window, "alert").mockImplementation(() => {});
});

beforeEach(() => {
  cleanup();
  get.mockReset();
  getPage.mockReset();
  post.mockReset();
  del.mockReset();
  download.mockClear();
  get.mockImplementation((path: string) => {
    if (path.startsWith("/auth/me")) return Promise.resolve(ADMIN);
    if (path.startsWith("/shifts/current")) return Promise.resolve(null);
    if (path.startsWith("/auth/companies")) return Promise.resolve([{ id: 1, name: "شركة ألف", code: "CO1", is_active: true }]);
    if (path.startsWith("/platform/companies")) return Promise.resolve([{ id: 1, name: "شركة المنصة", code: "PL1", is_active: false }]);
    return Promise.resolve([]);
  });
  getPage.mockImplementation((path: string) =>
    Promise.resolve(path.startsWith("/shifts")
      ? { items: [SHIFT], total: 1 }
      : { items: [], total: 0 }),
  );
  post.mockImplementation((path: string) =>
    Promise.resolve(String(path).includes("/close") ? { ...SHIFT, status: "closed", counted_cash: "290.00" } : {}),
  );
  del.mockResolvedValue(undefined);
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

const flush = (ms = 30) => new Promise((r) => setTimeout(r, ms));

describe("ShiftBar", () => {
  it("يفتح وردية جديدة عند عدم وجود وردية مفتوحة", async () => {
    const onChange = vi.fn();
    const { container } = wrap(<ShiftBar onChange={onChange} />);
    await flush();
    const open = Array.from(container.querySelectorAll("button")).find((b) => /فتح|open/i.test(b.textContent ?? ""));
    expect(open).toBeTruthy();
    fireEvent.click(open!);
    await flush();
    const cash = container.querySelector('input[type="number"]') as HTMLInputElement;
    fireEvent.change(cash, { target: { value: "500" } });
    fireEvent.submit(container.querySelector("form")!);
    await flush();
    expect(post).toHaveBeenCalledWith("/shifts/open", { opening_cash: "500" });
    expect(onChange).toHaveBeenCalledWith(true);
  });

  it("يغلق الوردية المفتوحة ويحسب الفرق", async () => {
    get.mockImplementation((path: string) => {
      if (path.startsWith("/auth/me")) return Promise.resolve(ADMIN);
      if (path.startsWith("/shifts/current")) return Promise.resolve(SHIFT);
      return Promise.resolve([]);
    });
    const onChange = vi.fn();
    const { container } = wrap(<ShiftBar onChange={onChange} />);
    await flush();
    const close = Array.from(container.querySelectorAll("button")).find((b) => /إغلاق/.test(b.textContent ?? ""));
    expect(close).toBeTruthy();
    fireEvent.click(close!);
    await flush();
    const cash = container.querySelector('input[type="number"]') as HTMLInputElement;
    fireEvent.change(cash, { target: { value: "300" } });
    await flush();
    expect(container.textContent).toContain("290");
    fireEvent.submit(container.querySelector("form")!);
    await flush();
    expect(post).toHaveBeenCalledWith("/shifts/7/close", expect.objectContaining({ counted_cash: "300" }));
    expect(onChange).toHaveBeenCalledWith(false);
  });
});

describe("Shifts page", () => {
  it("يعرض الورديات ويطبع PDF ويغلق وردية إداريًا", async () => {
    const { container } = wrap(<Shifts />);
    await flush(60);
    expect(document.body.textContent).toContain("cashier");

    const pdf = Array.from(container.querySelectorAll("button")).find((b) => /PDF/.test(b.textContent ?? ""));
    expect(pdf).toBeTruthy();
    fireEvent.click(pdf!);
    await flush();
    expect(download).toHaveBeenCalledWith("/shifts/7/pdf", "shift-7.pdf");

    const adminClose = Array.from(container.querySelectorAll("button")).find((b) => /إداري|إغلاق/.test(b.textContent ?? ""));
    expect(adminClose).toBeTruthy();
    fireEvent.click(adminClose!);
    await flush();
    const cash = document.querySelector('input[type="number"]') as HTMLInputElement;
    fireEvent.change(cash, { target: { value: "290" } });
    fireEvent.submit(document.querySelector('[role="dialog"] form')!);
    await flush();
    expect(post).toHaveBeenCalledWith("/shifts/7/close", expect.objectContaining({ counted_cash: "290" }));
  });
});

describe("SwitchCompany", () => {
  it("يسرد الشركات ويبدّل الشركة النشطة", async () => {
    const { container } = wrap(<SwitchCompany />);
    await flush(60);
    expect(document.body.textContent).toContain("شركة ألف");

    const pick = Array.from(container.querySelectorAll("button")).find((b) => /اختيار/.test(b.textContent ?? ""));
    expect(pick).toBeTruthy();
    fireEvent.click(pick!);
    await flush();
    expect(post).toHaveBeenCalledWith("/auth/switch-company", { company_id: 1 });
  });

  it("يعرض حالة فارغة عند عدم وجود شركات", async () => {
    get.mockImplementation((path: string) => {
      if (path.startsWith("/auth/me")) return Promise.resolve({ ...ADMIN, is_platform_admin: false });
      return Promise.resolve([]);
    });
    wrap(<SwitchCompany />);
    await waitFor(() => expect(document.body.textContent).toContain("لا توجد شركات"));
  });
});

describe("errlog", () => {
  it("يرسل أخطاء window.error وunhandledrejection مع تجاهل ضوضاء React", async () => {
    initErrorReporting();
    window.dispatchEvent(new ErrorEvent("error", { message: "Minified React error #425" }));
    window.dispatchEvent(new ErrorEvent("error", { message: "boom", error: new Error("boom") }));
    const rejection = new Event("unhandledrejection") as Event & { reason?: unknown };
    rejection.reason = new Error("rejected");
    window.dispatchEvent(rejection);
    await flush();
    expect(post).toHaveBeenCalledWith("/error-logs/client", expect.objectContaining({ source: "frontend" }));
    expect(post.mock.calls.some((c) => String(c[1]?.message).includes("425"))).toBe(false);
  });
});
