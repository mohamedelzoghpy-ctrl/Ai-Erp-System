/** وضع الكاشير الأوفلاين: قائمة انتظار محلية لفواتير POS + كاش منتجات للمخزن.
 *
 * عند انقطاع الشبكة تُحفظ الفاتورة في localStorage (بكل تفاصيل الإرسال الأصلية)
 * وتُعاد محاولة إرسالها كما هي إلى /pos/checkout عند عودة الاتصال —
 * فتُنشأ في الخادم بكل قيودها المحاسبية والمخزنية دون فرق عن بيع متصل.
 */
import { ApiError, api } from "./api";

const QUEUE_KEY = "pos-offline-sales";
const PRODUCT_CACHE_KEY = "pos-product-cache";
export const MAX_QUEUE = 100;

export interface OfflineSale {
  id: string;          // مرجع محلي للفاتورة المعلقة
  queuedAt: string;
  summary: string;     // وصف قصير: العميل · الإجمالي · عدد البنود
  payload: unknown;    // جسم /pos/checkout كما أُرسل — يعاد حرفيًا
  error?: string;      // آخر خطأ مزامنة (إن وجد)
  order_id?: number;   // يُسجل بعد نجاح الإرسال
  syncedAt?: string;
}

export function offlineQueue(): OfflineSale[] {
  try {
    const q = JSON.parse(localStorage.getItem(QUEUE_KEY) || "[]");
    return Array.isArray(q) ? (q as OfflineSale[]) : [];
  } catch {
    return [];
  }
}

export function pendingOfflineCount(): number {
  return offlineQueue().filter((s) => s.order_id === undefined).length;
}

function saveQueue(queue: OfflineSale[]) {
  localStorage.setItem(QUEUE_KEY, JSON.stringify(queue.slice(0, MAX_QUEUE)));
}

/** يضيف فاتورة لقائمة الانتظار — تُستدعى فقط عند فشل الشبكة (ApiError status 0). */
export function queueOfflineSale(payload: unknown, summary: string): OfflineSale {
  const entry: OfflineSale = {
    id: Math.random().toString(36).slice(2, 10),
    queuedAt: new Date().toISOString(),
    summary,
    payload,
  };
  const queue = [...offlineQueue(), entry].slice(-MAX_QUEUE); // الأقدم أولًا — يُرسل أولًا
  saveQueue(queue);
  return entry;
}

/** يعيد إرسال كل الفواتير المعلقة بالترتيب — يتوقف فور انقطاع الشبكة.
 * Returns { synced, failed, stillQueued }. */
export async function syncOfflineQueue(): Promise<{ synced: number; failed: number; stillQueued: number }> {
  const queue = offlineQueue();
  let synced = 0;
  let failed = 0;
  const remaining: OfflineSale[] = [];
  for (const sale of queue) {
    if (sale.order_id !== undefined) { remaining.push(sale); continue; } // متزامنة سابقًا — تبقى للسجل
    try {
      const r = await api.post<{ order_id: number }>("/pos/checkout", sale.payload);
      sale.order_id = r.order_id;
      sale.syncedAt = new Date().toISOString();
      sale.error = undefined;
      remaining.push(sale);
      synced += 1;
    } catch (e) {
      if (e instanceof ApiError && e.status === 0) {
        // ما زلنا أوفلاين — أوقف كل المحاولات وأبقِ الباقي كما هو
        remaining.push(sale, ...queue.slice(queue.indexOf(sale) + 1).filter((s) => s.order_id === undefined));
        saveQueue(remaining);
        return { synced, failed, stillQueued: remaining.filter((s) => s.order_id === undefined).length };
      }
      sale.error = e instanceof Error ? e.message : String(e);
      remaining.push(sale);
      failed += 1;
    }
  }
  // أبقِ آخر 50 سجل مزامنة فقط لتجربة الاستخدام النظيفة
  saveQueue(remaining.filter((s) => s.order_id !== undefined).slice(-50).concat(remaining.filter((s) => s.order_id === undefined)));
  return { synced, failed, stillQueued: remaining.filter((s) => s.order_id === undefined).length };
}

/** يزيل فاتورة معلقة رفض مزامنتها نهائيًا (قرار الكاشير بعد قراءة الخطأ). */
export function discardOfflineSale(id: string) {
  saveQueue(offlineQueue().filter((s) => s.id !== id));
}

// ================================================================ كاش المنتجات
interface ProductCache { [warehouse: string]: { at: string; products: unknown[] } }

function productCache(): ProductCache {
  try {
    return JSON.parse(localStorage.getItem(PRODUCT_CACHE_KEY) || "{}") as ProductCache;
  } catch {
    return {};
  }
}

/** يحفظ أصناف المخزن بعد جلب ناجح — تُستخدم عند الانقطاع. */
export function cacheProducts(warehouse: string, products: unknown[]) {
  if (!warehouse || !products.length) return;
  const cache = productCache();
  cache[warehouse] = { at: new Date().toISOString(), products };
  // أبقِ آخر 5 مخازن فقط
  const keys = Object.keys(cache);
  if (keys.length > 5) delete cache[keys[0]];
  localStorage.setItem(PRODUCT_CACHE_KEY, JSON.stringify(cache));
}

/** أصناف المخزن المخزنة محليًا (قد تكون قديمة) — null إن لا يوجد كاش. */
export function cachedProducts<T>(warehouse: string): { products: T[]; cachedAt: string } | null {
  const hit = productCache()[warehouse];
  if (!hit) return null;
  return { products: hit.products as T[], cachedAt: hit.at };
}
