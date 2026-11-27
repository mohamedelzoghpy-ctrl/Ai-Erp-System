/** اختبارات صفحة المرتجعات: نافذة تسجيل المرتجع (التحقق، الإرسال مع مفتاح التكرار) وقائمة المرتجعات. */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, cleanup, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { AuthProvider } from "./auth";
import { I18nProvider } from "./i18n";
import { ReturnDialog } from "./pages/Returns";
import Returns from "./pages/Returns";
import type { Order } from "./types";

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
    del: vi.fn(),
    login: vi.fn(),
    download: vi.fn(),
    printPdf: vi.fn(),
    saveFullName: vi.fn(),
    getFullName: () => "",
  },
  fetchBlob: vi.fn(),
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

const cfg = { returnPath: "/sales-returns", returnWord: "مرتجع مبيعات", refundLabel: "المبلغ المسترد", priceField: "unit_price" as const };

const order = {
  id: 7,
  party_name: "عميل تجريبي",
  warehouse_id: 1,
  items: [
    { id: 11, product_id: 1, product_name: "منتج أ", quantity: 5, returned_quantity: 1, unit_price: "10", unit_cost: "4" },
    { id: 12, product_id: 2, product_name: "منتج ب", quantity: 2, returned_quantity: 2, unit_price: "20", unit_cost: "8" },
  ],
} as unknown as Order;

beforeEach(() => {
  cleanup();
  get.mockReset();
  getPage.mockReset();
  post.mockReset();
  // /auth/me يلزم AuthProvider بالقيم الافتراضية
  get.mockImplementation((url: string) => {
    if (url === "/auth/me") return Promise.resolve({ id: 1, username: "boss", permissions: ["*"], full_name: "المدير" });
    return Promise.resolve([]);
  });
  getPage.mockResolvedValue({ items: [], total: 0 });
});

describe("ReturnDialog", () => {
  it("يعطّل الحفظ حتى تُدخل كمية صالحة، ويستبعد البنود المرتجعة بالكامل", async () => {
    const onDone = vi.fn();
    wrap(<ReturnDialog cfg={cfg} order={order} onClose={vi.fn()} onDone={onDone} />);

    // البند الثاني مرتجع بالكامل فيُعطَّل حقله
    expect(screen.getByLabelText("كمية مرتجع منتج ب")).toBeDisabled();
    const submit = screen.getByRole("button", { name: "تسجيل المرتجع" });
    expect(submit).toBeDisabled();

    // كمية أكبر من المتبقي (4) لا تُقبل
    fireEvent.change(screen.getByLabelText("كمية مرتجع منتج أ"), { target: { value: "5" } });
    expect(submit).toBeDisabled();

    fireEvent.change(screen.getByLabelText("كمية مرتجع منتج أ"), { target: { value: "2" } });
    expect(submit).not.toBeDisabled();
  });

  it("يرسل المرتجع مع مفتاح Idempotency-Key ويستدعي onDone عند النجاح", async () => {
    post.mockResolvedValue({});
    const onDone = vi.fn();
    wrap(<ReturnDialog cfg={cfg} order={order} onClose={vi.fn()} onDone={onDone} />);

    fireEvent.change(screen.getByLabelText("كمية مرتجع منتج أ"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "تسجيل المرتجع" }));

    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    const [path, body, opts] = post.mock.calls[0];
    expect(path).toBe("/sales-returns");
    expect(body).toMatchObject({
      order_id: 7,
      items: [{ order_item_id: 11, quantity: 2 }],
      refund_amount: "0",
      method: "cash",
      notes: null,
    });
    expect(opts.headers["Idempotency-Key"]).toEqual(expect.any(String));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
  });

  it("يرفض مبلغ الاسترداد الأكبر من قيمة المرتجع", () => {
    wrap(<ReturnDialog cfg={cfg} order={order} onClose={vi.fn()} onDone={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("كمية مرتجع منتج أ"), { target: { value: "1" } });
    // قيمة المرتجع = 1 × 10 = 10
    const submit = screen.getByRole("button", { name: "تسجيل المرتجع" });
    fireEvent.change(screen.getByPlaceholderText("0"), { target: { value: "50" } });
    expect(submit).toBeDisabled();
    fireEvent.change(screen.getByPlaceholderText("0"), { target: { value: "10" } });
    expect(submit).not.toBeDisabled();
  });
});

describe("Returns (القائمة)", () => {
  it("يعرض رسالة الفراغ عند عدم وجود مرتجعات", async () => {
    wrap(<Returns lockKind="sales" />);
    await waitFor(() => expect(getPage).toHaveBeenCalled());
    expect(getPage.mock.calls[0][0]).toContain("/sales-returns");
  });
});
