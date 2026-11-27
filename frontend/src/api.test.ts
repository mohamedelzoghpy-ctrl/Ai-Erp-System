/** اختبارات طبقة الاتصال api.ts — تحويل الأخطاء، التوكن، ورسائل FastAPI. */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { ApiError, api, qs, setToken, setUnauthorizedHandler, setLicenseExpiredHandler } from "./api";

// استجابة fetch وهمية — نص + حالة + ترويسات
function mockRes(status: number, body: unknown = null, headers: Record<string, string> = {}) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers(headers),
    text: () => Promise.resolve(body === null ? "" : JSON.stringify(body)),
  };
}

const fetchMock = vi.fn();
beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
  setToken("tok-123");
});
afterEach(() => {
  setToken(null);
  setUnauthorizedHandler(null);
  setLicenseExpiredHandler(null);
  vi.unstubAllGlobals();
});

describe("qs", () => {
  it("يبني استعلامًا من القيم المعرفة فقط", () => {
    expect(qs({ a: 1, b: "x", skip: undefined, skip2: null, skip3: "", skip4: false })).toBe("?a=1&b=x");
    expect(qs({ keep_false: false })).toBe(""); // false يُهمل مثل undefined
  });
});

describe("api.get", () => {
  it("يرسل التوكن في الترويسة ويحلل الاستجابة", async () => {
    fetchMock.mockResolvedValue(mockRes(200, { id: 7 }));
    const data = await api.get<{ id: number }>("/products/7");
    expect(data).toEqual({ id: 7 });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toContain("/api/products/7");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer tok-123");
  });

  it("انقطاع الشبكة → ApiError بحالة 0", async () => {
    fetchMock.mockRejectedValue(new Error("offline"));
    await expect(api.get("/x")).rejects.toMatchObject({ status: 0, message: "تعذّر الاتصال بالخادم، تحقق من الشبكة" });
  });

  it("الإصلاح الذاتي: فشل شبكة عابر على GET يُعاد مرة واحدة وينجح", async () => {
    // محاولة أولى تفشل بشبكة، ثانية تنجح — GET فقط
    fetchMock.mockRejectedValueOnce(new Error("transient"));
    fetchMock.mockResolvedValueOnce(mockRes(200, { healed: true }));
    const data = await api.get<{ healed: boolean }>("/x");
    expect(data).toEqual({ healed: true });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("POST لا يُعاد عند فشل الشبكة — خطر الازدواج ممنوع", async () => {
    fetchMock.mockRejectedValue(new Error("offline"));
    await expect(api.post("/payments", { amount: 1 })).rejects.toMatchObject({ status: 0 });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("POST يقبل ترويسات اختيارية", async () => {
    fetchMock.mockResolvedValue(mockRes(201, { id: 1 }));
    await api.post("/sales-returns", { notes: "x" }, { headers: { "Idempotency-Key": "request-1" } });
    const [, init] = fetchMock.mock.calls[0];
    expect((init.headers as Record<string, string>)["Idempotency-Key"]).toBe("request-1");
  });

  it("detail نصي → رسالة الخادم كما هي", async () => {
    fetchMock.mockResolvedValue(mockRes(400, { detail: "الكمية غير كافية" }));
    const err = (await api.get("/x").catch((e) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(400);
    expect(err.message).toBe("الكمية غير كافية");
  });

  it("أخطاء تحقق FastAPI (مصفوفة) → حقل: رسالة مفصولة بفاصلة", async () => {
    fetchMock.mockResolvedValue(
      mockRes(422, {
        detail: [
          { loc: ["body", "items", "price"], msg: "أكبر من صفر مطلوب" },
          { loc: ["body", "name"], msg: "مطلوب" },
        ],
      }),
    );
    await expect(api.post("/x", {})).rejects.toThrow("price: أكبر من صفر مطلوب، name: مطلوب");
  });

  it("403 و401 → رسائل عربية واضحة", async () => {
    fetchMock.mockResolvedValue(mockRes(403, {}));
    await expect(api.del("/x")).rejects.toThrow("ليس لديك صلاحية لهذا الإجراء");
    fetchMock.mockResolvedValue(mockRes(401, {}));
    await expect(api.get("/x")).rejects.toThrow("انتهت الجلسة، سجّل الدخول من جديد");
  });

  it("401 خارج تسجيل الدخول يستدعي معالج الجلسة المنتهية", async () => {
    const onUnauth = vi.fn();
    setUnauthorizedHandler(onUnauth);
    fetchMock.mockResolvedValue(mockRes(401, {}));
    await expect(api.get("/x")).rejects.toMatchObject({ status: 401 });
    expect(onUnauth).toHaveBeenCalledTimes(1);
  });

  it("رسالة انتهاء الرخصة تستدعي معالج الرخصة", async () => {
    const onLicense = vi.fn();
    setLicenseExpiredHandler(onLicense);
    fetchMock.mockResolvedValue(mockRes(403, { detail: "انتهت رخصة النظام" }));
    await expect(api.get("/x")).rejects.toThrow("انتهت رخصة النظام");
    expect(onLicense).toHaveBeenCalledTimes(1);
  });

  it("استجابة 204 → undefined بلا محاولة تحليل", async () => {
    fetchMock.mockResolvedValue(mockRes(204));
    expect(await api.del("/x")).toBeUndefined();
  });

  it("getPage يقرأ X-Total-Count", async () => {
    fetchMock.mockResolvedValue(mockRes(200, [1, 2], { "X-Total-Count": "57" }));
    const page = await api.getPage<number>("/products");
    expect(page).toEqual({ items: [1, 2], total: 57 });
  });
});

describe("api.login", () => {
  it("يرسل بيانات الدخول بصيغة form-urlencoded", async () => {
    fetchMock.mockResolvedValue(mockRes(200, { access_token: "t" }));
    await api.login("u", "p");
    const [, init] = fetchMock.mock.calls[0];
    expect(init.headers["Content-Type"]).toBe("application/x-www-form-urlencoded");
    expect(init.body.toString()).toContain("username=u");
  });
});
