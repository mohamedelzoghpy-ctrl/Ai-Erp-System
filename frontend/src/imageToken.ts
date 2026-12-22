/** توكن الصور قصير العمر (typ=image) — ملاحظة مراجعة 2026-11-29:
 *  وسوم <img> لا ترسل ترويسات، وكان توكن الجلسة الكامل يُمرر في سترينغ الاستعلام
 *  فيُسجَّل حرفياً في سجلات nginx/البروكسي. الآن: نطلب من /auth/image-token توكن
 *  مخصصاً (10 دقائق افتراضياً) نكاشيه هنا ونمرره في itok — ولا يصلح جلسة كاملة. */
import { api } from "./api";

let cached: { value: string; expiresAt: number } | null = null;
let inflight: Promise<string | null> | null = null;

export function getImageToken(): Promise<string | null> {
  if (cached && Date.now() < cached.expiresAt) return Promise.resolve(cached.value);
  if (!inflight) {
    inflight = api
      .post<{ image_token: string; expires_minutes: number }>("/auth/image-token")
      .then((r) => {
        cached = {
          value: r.image_token,
          expiresAt: Date.now() + Math.max(30, r.expires_minutes * 60 - 60) * 1000,
        };
        return cached.value;
      })
      .catch(() => null)
      .finally(() => {
        inflight = null;
      });
  }
  return inflight;
}

/** رابط صورة منتج جاهز لوسم <img> — أو null إن تعذر إصدار التوكن. */
export function productImageUrl(productId: number): Promise<string | null> {
  return getImageToken().then((tok) =>
    tok ? `/api/products/${productId}/image?itok=${encodeURIComponent(tok)}` : null,
  );
}
