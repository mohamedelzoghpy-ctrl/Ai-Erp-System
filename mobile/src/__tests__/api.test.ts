/** طبقة الـAPI: دورة التوكنات + تجديد شفاف عند 401 + رسائل الخطأ العربية + التنزيل المصادق. */

jest.mock("expo-constants", () => ({ __esModule: true, default: { expoConfig: null } }));

const mockStore = new Map<string, string>();
jest.mock("expo-secure-store", () => ({
  setItemAsync: jest.fn((k: string, v: string) => { mockStore.set(k, v); return Promise.resolve(); }),
  getItemAsync: jest.fn((k: string) => Promise.resolve(mockStore.get(k) ?? null)),
  deleteItemAsync: jest.fn((k: string) => { mockStore.delete(k); return Promise.resolve(); }),
}));

jest.mock("expo-file-system/legacy", () => ({
  cacheDirectory: "/cache/",
  downloadAsync: jest.fn(),
}));

const resp = (status: number, body: any = {}) => ({
  status,
  ok: status >= 200 && status < 300,
  json: async () => body,
});

const fetchMock = () => {
  const calls: { url: string; init: any }[] = [];
  const impl = jest.fn(async (url: string, init: any = {}) => {
    calls.push({ url, init });
    return (global as any).__nextResponses.shift() ?? resp(500);
  });
  (global as any).fetch = impl;
  return calls;
};

import { api, hasTokens, loadTokens, clearTokens, saveTokens } from "../api";

beforeEach(() => {
  mockStore.clear();
  (global as any).__nextResponses = [];
  return clearTokens();
});

describe("دورة التوكنات", () => {
  test("saveTokens ثم hasTokens ثم loadTokens ثم clearTokens", async () => {
    expect(hasTokens()).toBe(false);
    await saveTokens("acc-1", "ref-1");
    expect(hasTokens()).toBe(true);
    // محاكاة إعادة تشغيل التطبيق: الذاكرة فارغة والقراءة من SecureStore
    await loadTokens();
    expect(hasTokens()).toBe(true);
    await clearTokens();
    expect(hasTokens()).toBe(false);
    expect(mockStore.has("mozad_access")).toBe(false);
    expect(mockStore.has("mozad_refresh")).toBe(false);
  });

  test("الاسم الكامل يُحفظ ويُقرأ", async () => {
    api.saveFullName("محمد أحمد");
    expect(api.getFullName()).toBe("محمد أحمد");
    await loadTokens();
    expect(api.getFullName()).toBe("محمد أحمد");
    api.saveFullName(null);
    expect(api.getFullName()).toBe("");
  });
});

describe("request: تجديد شفاف عند 401", () => {
  test("401 → refresh ناجح → إعادة المحاولة بالتوكن الجديد", async () => {
    await saveTokens("old-acc", "ref-1");
    const calls = fetchMock();
    (global as any).__nextResponses = [
      resp(401),
      resp(200, { access_token: "new-acc", refresh_token: "ref-2" }),
      resp(200, { hello: "world" }),
    ];
    const data = await api.get<{ hello: string }>("/me");
    expect(data.hello).toBe("world");
    // الطلب الأصلي ثم refresh ثم إعادة المحاولة
    expect(calls.length).toBe(3);
    expect(calls[1].url).toContain("/auth/refresh");
    expect(JSON.parse(calls[1].init.body)).toEqual({ refresh_token: "ref-1" });
    expect(calls[2].init.headers.Authorization).toBe("Bearer new-acc");
    expect(hasTokens()).toBe(true);
  });

  test("401 وفشل التجديد → مسح التوكنات ورسالة عربية", async () => {
    await saveTokens("old-acc", "dead-ref");
    fetchMock();
    (global as any).__nextResponses = [resp(401), resp(401)];
    await expect(api.get("/me")).rejects.toThrow("انتهت الجلسة");
    expect(hasTokens()).toBe(false);
  });

  test("خطأ غير 401 يستخرج detail من جسم الاستجابة", async () => {
    fetchMock();
    (global as any).__nextResponses = [resp(422, { detail: "المبلغ غير صحيح" })];
    await expect(api.post("/payments", {})).rejects.toThrow("المبلغ غير صحيح");
  });

  test("بلا توكن: لا ترويسة Authorization", async () => {
    const calls = fetchMock();
    (global as any).__nextResponses = [resp(200, { ok: 1 })];
    await api.get("/public");
    expect(calls[0].init.headers.Authorization).toBeUndefined();
  });
});

describe("download المصادق", () => {
  test("بلا توكن يرفض برسالة عربية", async () => {
    await expect(api.download("/reports/x.pdf")).rejects.toThrow("انتهت الجلسة");
  });

  test("نجاح التنزيل يضيف ترويسة التوكن ويعيد المسار", async () => {
    await saveTokens("tok", "r");
    const { downloadAsync } = require("expo-file-system/legacy");
    (downloadAsync as jest.Mock).mockResolvedValue({ status: 200, uri: "/cache/mozad-1-x.pdf" });
    const uri = await api.download("/reports/x.pdf");
    expect(uri).toBe("/cache/mozad-1-x.pdf");
    expect(downloadAsync).toHaveBeenCalledWith(
      expect.stringContaining("/reports/x.pdf"),
      expect.stringContaining("/cache/"),
      { headers: { Authorization: "Bearer tok" } },
    );
  });

  test("حالة غير 200 ترفض برسالة عربية", async () => {
    await saveTokens("tok", "r");
    const { downloadAsync } = require("expo-file-system/legacy");
    (downloadAsync as jest.Mock).mockResolvedValue({ status: 403, uri: "/cache/x" });
    await expect(api.download("/reports/x.pdf")).rejects.toThrow("تعذر تنزيل الملف (403)");
  });
});
