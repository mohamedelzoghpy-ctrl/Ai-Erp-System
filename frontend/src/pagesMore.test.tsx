/** اختبارات صفحات إضافية: تسجيل الدخول (أهم شاشة) · مراكز العمل (تصنيع) · المندوبين (حماية سلوك الترتيب الرقمي) · سجل الأخطاء. */
import { describe, it, expect, vi, beforeEach, beforeAll } from "vitest";
import { render, screen, waitFor, cleanup, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { AuthProvider } from "./auth";
import { I18nProvider } from "./i18n";
import Login from "./pages/Login";
import WorkCenters from "./pages/WorkCenters";
import SalesReps from "./pages/SalesReps";
import ErrorLogPage from "./pages/ErrorLogPage";
import DocTemplatesPage from "./pages/DocTemplatesPage";

const get = vi.fn();
const getPage = vi.fn();
const post = vi.fn();
const del = vi.fn();
const loginFn = vi.fn();
const fetchBlobFn = vi.fn().mockResolvedValue(new Blob(["%PDF-test"], { type: "application/pdf" }));

vi.mock("./api", () => ({
  api: {
    get: (...a: unknown[]) => get(...a),
    getPage: (...a: unknown[]) => getPage(...a),
    post: (...a: unknown[]) => post(...a),
    patch: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
    del: (...a: unknown[]) => del(...a),
    login: (...a: unknown[]) => loginFn(...a),
    download: vi.fn().mockResolvedValue("/tmp/x"),
    printPdf: vi.fn().mockResolvedValue(undefined),
    saveFullName: vi.fn(),
    getFullName: () => "",
  },
  // fetchBlob تصدير مستقل أعلى المستوى (كما في api.ts) — ليس داخل api
  fetchBlob: (...a: unknown[]) => fetchBlobFn(...a),
  qs: () => "",
  getToken: () => null,
  setToken: vi.fn(),
  setUnauthorizedHandler: vi.fn(),
  setLicenseExpiredHandler: vi.fn(),
}));

const wrap = (ui: React.ReactNode, path = "/") =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <I18nProvider>
        <AuthProvider>{ui}</AuthProvider>
      </I18nProvider>
    </MemoryRouter>,
  );

// jsdom بلا createObjectURL — polyfill حتى تعمل معاينة PDF الحية داخل الاختبارات
beforeAll(() => {
  (URL as unknown as { createObjectURL?: unknown }).createObjectURL ??= () => "blob:mock-preview";
  (URL as unknown as { revokeObjectURL?: unknown }).revokeObjectURL ??= () => {};
});

beforeEach(() => {
  cleanup();
  get.mockReset();
  getPage.mockReset();
  post.mockReset();
  del.mockReset();
  loginFn.mockReset();
});

describe("Login", () => {
  it("يعرض نموذج الدخول ويستدعي المصادقة بالبيانات المدخلة", async () => {
    loginFn.mockResolvedValue({ access_token: "tok-1", refresh_token: "r1" });
    get.mockResolvedValue({ id: 1, username: "boss", permissions: [], full_name: "المدير" });
    wrap(<Login />);

    const user = screen.getByLabelText(/اسم المستخدم|username/i);
    const pass = screen.getByLabelText(/كلمة المرور|password/i);
    fireEvent.change(user, { target: { value: "boss" } });
    fireEvent.change(pass, { target: { value: "long-password-123" } });
    fireEvent.click(screen.getByRole("button", { name: /دخول|تسجيل الدخول|login/i }));

    await waitFor(() => expect(loginFn).toHaveBeenCalledWith("boss", "long-password-123"));
    // بعد نجاح الدخول: /auth/me يُستدعى لجلب الصلاحيات
    await waitFor(() => expect(get).toHaveBeenCalledWith("/auth/me"));
  });

  it("فشل الدخول يعرض رسالة خطأ ولا يستدعي /auth/me", async () => {
    loginFn.mockRejectedValue(new Error("بيانات الدخول غير صحيحة"));
    wrap(<Login />);
    fireEvent.change(screen.getByLabelText(/اسم المستخدم|username/i), { target: { value: "boss" } });
    fireEvent.change(screen.getByLabelText(/كلمة المرور|password/i), { target: { value: "wrong-pass" } });
    fireEvent.click(screen.getByRole("button", { name: /دخول|تسجيل الدخول|login/i }));
    await waitFor(() => expect(screen.getByText("بيانات الدخول غير صحيحة")).toBeInTheDocument());
    expect(get).not.toHaveBeenCalledWith("/auth/me");
  });
});

describe("WorkCenters", () => {
  it("يعرض مراكز العمل وأداء كل مركز من تقرير الإنتاج", async () => {
    get.mockImplementation((path: string) => {
      if (path === "/work-centers") {
        return Promise.resolve([
          { id: 1, name: "خط تعبئة", capacity_per_hour: 120, hourly_cost: "50", is_active: true },
          { id: 2, name: "قص يدوي", capacity_per_hour: null, hourly_cost: null, is_active: false },
        ]);
      }
      if (path === "/production-orders/reports/work-centers") {
        return Promise.resolve({
          rows: [{ work_center_id: 1, name: "خط تعبئة", orders_count: 3, qty_done: 250, qty_scrapped: 2, planned_minutes: 600 }],
          total_planned_minutes: 600,
          total_actual_minutes: 540,
        });
      }
      return Promise.resolve([]);
    });
    wrap(<WorkCenters />);

    expect(await screen.findByText("خط تعبئة")).toBeInTheDocument();
    expect(screen.getByText("قص يدوي")).toBeInTheDocument();
    // أداء المركز: عدد الأوامر من صف التقرير المرتبط بـ work_center_id
    await waitFor(() => expect(screen.getByText("3")).toBeInTheDocument());
    expect(get).toHaveBeenCalledWith("/work-centers");
    expect(get).toHaveBeenCalledWith("/production-orders/reports/work-centers");
  });
});

describe("SalesReps", () => {
  it("يعرض المندوبين وعمولاتهم", async () => {
    get.mockImplementation((path: string) => {
      if (path === "/reps") {
        return Promise.resolve([
          { id: 1, company_id: 1, name: "مندوب القاهرة", code: "R-01", phone: "010", branch_ids: [2, 11], commission_percent: "2.5", is_active: true, created_at: "2026-01-01" },
          { id: 2, company_id: 1, name: "مندوب الجيزة", code: "R-02", phone: null, branch_ids: [], commission_percent: "1", is_active: false, created_at: "2026-01-01" },
        ]);
      }
      if (path === "/company/branches") return Promise.resolve([{ id: 2, name: "فرع أ" }, { id: 11, name: "فرع ب" }]);
      if (path.startsWith("/reports/reps-commissions")) return Promise.resolve([]);
      if (path.startsWith("/reports/customer-credits")) return Promise.resolve([]);
      return Promise.resolve([]);
    });
    wrap(<SalesReps />);

    expect(await screen.findByText("مندوب القاهرة")).toBeInTheDocument();
    expect(screen.getByText("مندوب الجيزة")).toBeInTheDocument();
    // نسبة العمولة معروضة كما هي
    expect(screen.getByText("2.5")).toBeInTheDocument();
  });
});

describe("ErrorLogPage", () => {
  const row = {
    id: 42,
    created_at: "2026-11-20T15:00:00Z",
    level: "error",
    source: "backend",
    kind: "http_5xx",
    path: "/journal-entries",
    method: "POST",
    status_code: 500,
    company_id: 1,
    user_id: 1,
    username: "boss",
    exception_type: "RuntimeError",
    message: "boom-for-test",
    request_body: '{"amount": "***"}',
    user_agent: "vitest",
    fingerprint: "abc123def456abc123def456abc12345",
  };

  it("يعرض قائمة الأخطاء ويفتح التفاصيل الكاملة بالأثر عند الضغط", async () => {
    getPage.mockResolvedValue({ items: [row], total: 1 });
    get.mockResolvedValue({ ...row, traceback: "Traceback (most recent call last):\n  RuntimeError: boom-for-test" });
    wrap(<ErrorLogPage />);

    expect(await screen.findByText("boom-for-test")).toBeInTheDocument();
    expect(getPage).toHaveBeenCalledWith(expect.stringContaining("/error-logs?"));
    // الضغط على الصف يجلب التفاصيل الكاملة
    fireEvent.click(screen.getByText("boom-for-test"));
    await waitFor(() => expect(get).toHaveBeenCalledWith("/error-logs/42"));
    expect(await screen.findByText(/Traceback \(most recent call last\)/)).toBeInTheDocument();
    // RuntimeError يظهر في موضعين (النوع + الأثر) — يكفي وجوده
    expect(screen.getAllByText(/RuntimeError/).length).toBeGreaterThan(0);
  });

  it("زر الإصلاح الذاتي: ينفذ الأفعال آليا ويعرض عداد التقدم والنتيجة", async () => {
    getPage.mockResolvedValue({ items: [], total: 0 });
    get.mockImplementation((path: string) => {
      if (path.startsWith("/error-logs/remediate/catalog")) {
        return Promise.resolve([
          { key: "dispose_db_pool", label: "إعادة تهيئة اتصالات قاعدة البيانات", description: "عالج الاتصالات المعلقة." },
          { key: "purge_old_errors", label: "تنظيف سجل الأخطاء القديم", description: "تنظيف السجل." },
        ]);
      }
      if (path.startsWith("/error-logs/summary")) return Promise.resolve([]);
      return Promise.resolve({ items: [], total: 0 });
    });
    post.mockResolvedValue({ ok: true, result: "فُرِّغ تجمع الاتصالات" });
    wrap(<ErrorLogPage />);

    fireEvent.click(await screen.findByText("الإصلاح الذاتي"));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/error-logs/remediate", { action: "dispose_db_pool" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/error-logs/remediate", { action: "purge_old_errors" }));
    expect(await screen.findByText(/فُرِّغ تجمع الاتصالات/)).toBeInTheDocument();
  });

  it("عرض الأسباب المتكررة: مجمعة بالبصمة مع التكرار والإجراء المقترح وزر التصفية", async () => {
    getPage.mockResolvedValue({ items: [], total: 0 });
    get.mockImplementation((path: string) => {
      if (path.startsWith("/error-logs/summary")) {
        return Promise.resolve([
          { fingerprint: row.fingerprint, kind: "http_5xx", exception_type: "RuntimeError", path: "/journal-entries", count: 7, last_seen: "2026-11-20T15:00:00Z", status_code: 500, suggestion: "خطأ برمجي غير متوقع — الأثر الكامل في صفحة التفاصيل" },
        ]);
      }
      return Promise.resolve({ items: [], total: 0 });
    });
    wrap(<ErrorLogPage />);
    fireEvent.click(await screen.findByText("الأسباب المتكررة"));

    expect(await screen.findByText("7×")).toBeInTheDocument();
    expect(screen.getByText("RuntimeError")).toBeInTheDocument();
    // عمود الإجراء المقترح يعرض النص المعروف للنوع
    expect(screen.getByText(/خطأ برمجي غير متوقع/)).toBeInTheDocument();
    // زر العرض يصفّي القائمة بالبصمة
    fireEvent.click(screen.getByText("عرض السجلات"));
    await waitFor(() => expect(screen.getByText(/مُصفّى بالبصمة/)).toBeInTheDocument());
  });
});

describe("DocTemplatesPage", () => {
  it("يعرض الأنواع والنماذج مع شارة الافتراضي وزر المعاينة", async () => {
    get.mockImplementation((path: string) => {
      if (path === "/doc-templates/types") {
        return Promise.resolve({
          doc_types: { sales_invoice: "فاتورة بيع", transfer: "التحويل المخزني" },
          layouts: { classic: "كلاسيكي", modern: "حديث", compact: "مصغر" },
        });
      }
      if (path.startsWith("/doc-templates?")) {
        return Promise.resolve([
          { id: 9, doc_type: "sales_invoice", name: "نموذج الورش", layout: "modern", config: { header_note: "بسم الله" }, is_default: true, created_at: "2026-11-20T10:00:00Z" },
        ]);
      }
      if (path.startsWith("/doc-templates/assignments")) {
        return Promise.resolve([{ user_id: 1, username: "boss", full_name: null, template_id: 9 }]);
      }
      return Promise.resolve([]);
    });
    wrap(<DocTemplatesPage />);

    expect(await screen.findByText("نموذج الورش")).toBeInTheDocument();
    expect(screen.getByText("افتراضي الشركة")).toBeInTheDocument();
    expect(screen.getByText(/بسم الله/)).toBeInTheDocument();
    // تبويبات الأنواع من الخادم
    expect(screen.getByText("التحويل المخزني")).toBeInTheDocument();
    // المعاينة: النقر يفتح نافذة مرئية — لا تظهر إلا بعد نجاح جلب الـ PDF
    fireEvent.click(screen.getByRole("button", { name: "معاينة" }));
    expect(await screen.findByText("معاينة النموذج")).toBeInTheDocument();
    expect(screen.getByText("طباعة")).toBeInTheDocument();
  });
});
