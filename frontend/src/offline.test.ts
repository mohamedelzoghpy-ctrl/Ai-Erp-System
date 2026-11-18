/** اختبارات وضع الكاشير الأوفلاين — قائمة الانتظار والمزامنة وكاش الأصناف. */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { ApiError, api } from "./api";

// مزج الوحدة الحقيقية مع وهمٍ لدالة post فقط — ApiError الحقيقي مهم لفرع الانقطاع.
vi.mock("./api", async (importOriginal) => {
  const mod = await importOriginal<typeof import("./api")>();
  return { ...mod, api: { ...mod.api, post: vi.fn() } };
});

import {
  offlineQueue,
  pendingOfflineCount,
  queueOfflineSale,
  syncOfflineQueue,
  discardOfflineSale,
  cacheProducts,
  cachedProducts,
  MAX_QUEUE,
} from "./offline";

const postMock = vi.mocked(api.post);

beforeEach(() => {
  localStorage.clear();
  postMock.mockReset();
});
afterEach(() => {
  localStorage.clear();
});

describe("قائمة انتظار البيع الأوفلاين", () => {
  it("يضيف فاتورة ويعيد عدّ المعلقة", () => {
    const entry = queueOfflineSale({ items: [] }, "عميل · 100 ج.م · بندان");
    expect(entry.summary).toBe("عميل · 100 ج.م · بندان");
    expect(pendingOfflineCount()).toBe(1);
    expect(offlineQueue()[0].payload).toEqual({ items: [] });
  });

  it("تُقص القائمة عند الحد الأقصى (الأقدم يُحذف)", () => {
    for (let i = 0; i < MAX_QUEUE + 10; i++) queueOfflineSale({ i }, `فاتورة ${i}`);
    const q = offlineQueue();
    expect(q.length).toBe(MAX_QUEUE);
    expect(q[0].summary).toBe(`فاتورة 10`); // الأقدم عشر فواتير خرجت
  });

  it("discardOfflineSale يزيل بمطابقة المعرف فقط", () => {
    const a = queueOfflineSale({}, "أ");
    queueOfflineSale({}, "ب");
    discardOfflineSale(a.id);
    expect(offlineQueue().length).toBe(1);
    expect(offlineQueue()[0].summary).toBe("ب");
  });
});

describe("syncOfflineQueue", () => {
  it("النجاح: يُسجل order_id وsyncedAt وتنخفض المعلقة إلى صفر", async () => {
    queueOfflineSale({ total: 100 }, "أ");
    postMock.mockResolvedValue({ order_id: 42 });
    const r = await syncOfflineQueue();
    expect(postMock).toHaveBeenCalledWith("/pos/checkout", { total: 100 });
    expect(r).toMatchObject({ synced: 1, failed: 0, stillQueued: 0 });
    const saved = offlineQueue()[0];
    expect(saved.order_id).toBe(42);
    expect(saved.syncedAt).toBeTruthy();
    expect(pendingOfflineCount()).toBe(0);
  });

  it("الفواتير المتزامنة تبقى في القائمة كسجل وتُرسل المعلقة فقط", async () => {
    const done = queueOfflineSale({ i: 1 }, "متزامنة");
    done.order_id = 5;
    localStorage.setItem("pos-offline-sales", JSON.stringify([done]));
    queueOfflineSale({ i: 2 }, "معلقة");
    postMock.mockResolvedValue({ order_id: 6 });
    const r = await syncOfflineQueue();
    expect(postMock).toHaveBeenCalledTimes(1); // المتزامنة لم تُرسل
    expect(r.synced).toBe(1);
  });

  it("انقطاع الشبكة (status 0) يوقف كل المزامنة ويحفظ الباقي دون تعديل", async () => {
    queueOfflineSale({ i: 1 }, "أ");
    queueOfflineSale({ i: 2 }, "ب");
    postMock.mockRejectedValue(new ApiError(0, "تعذّر الاتصال بالخادم"));
    const r = await syncOfflineQueue();
    expect(r).toMatchObject({ synced: 0, failed: 0, stillQueued: 2 });
    expect(postMock).toHaveBeenCalledTimes(1); // توقفت عند أول انقطاع
    const q = offlineQueue();
    expect(q.length).toBe(2);
    expect(q[0].error).toBeUndefined(); // بلا خطأ مزامنة — مجرد انقطاع
  });

  it("رفض الخادم الحقيقي (400) يسجل الخطأ ويكمل البقية", async () => {
    queueOfflineSale({ i: 1 }, "مرفوضة");
    queueOfflineSale({ i: 2 }, "ناجحة");
    postMock
      .mockRejectedValueOnce(new ApiError(400, "الكمية غير كافية"))
      .mockResolvedValueOnce({ order_id: 9 });
    const r = await syncOfflineQueue();
    expect(r).toMatchObject({ synced: 1, failed: 1 });
    const rejected = offlineQueue().find((s) => s.summary === "مرفوضة");
    expect(rejected?.error).toBe("الكمية غير كافية");
    expect(rejected?.order_id).toBeUndefined(); // تبقى معلقة لقرار الكاشير
    expect(pendingOfflineCount()).toBe(1);
  });

  it("التزامن: أقدم فاتورة تُرسل أولًا", async () => {
    queueOfflineSale({ i: 1 }, "أولًا");
    queueOfflineSale({ i: 2 }, "ثانيًا");
    postMock.mockResolvedValue({ order_id: 1 });
    await syncOfflineQueue();
    expect(postMock.mock.calls[0][1]).toEqual({ i: 1 });
    expect(postMock.mock.calls[1][1]).toEqual({ i: 2 });
  });
});

describe("كاش أصناف المخزن", () => {
  it("يحفظ ويسترجع بأي مخزن", () => {
    cacheProducts("w1", [{ id: 1 }]);
    expect(cachedProducts<{ id: number }>("w1")?.products).toEqual([{ id: 1 }]);
    expect(cachedProducts("w2")).toBeNull();
  });

  it("يحفظ آخر 5 مخازن فقط (الأقدم يُحذف)", () => {
    for (let i = 1; i <= 6; i++) cacheProducts(`w${i}`, [{ id: i }]);
    expect(cachedProducts("w1")).toBeNull(); // الأقدم خرج
    expect(cachedProducts("w6")).not.toBeNull();
  });

  it("يتجاهل المخزن الفارغ أو القائمة الفارغة", () => {
    cacheProducts("", [{ id: 1 }]);
    cacheProducts("w", []);
    expect(cachedProducts("")).toBeNull();
    expect(cachedProducts("w")).toBeNull();
  });
});
