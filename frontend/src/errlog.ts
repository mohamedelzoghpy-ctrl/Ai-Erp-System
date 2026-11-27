/** مُبلّغ أخطاء الواجهة: كل خطأ JS غير متوقع أو Promise مرفوض يُرسل لسجل الأخطاء الدائم.
 *  حماية من الحلقة والضوضاء: حد 20 تقريرًا للجلسة + تجاهل أخطاء إرسال التقرير نفسه. */
import { api } from "./api";

let sent = 0;
const seen = new Set<string>();

// أخطاء جدولة React التي تتعافى ذاتيًا (Suspense أثناء إدخال متزامن — يظهر فallback ثم
// يكمل): ليست أعطال تطبيق، وتسجيلها يلوث السجل بلا قيمة تشخيصية. تُحدَّث القائمة إن تغيّرت
// السلوكيات مع ترقيات React.
const RECOVERABLE_REACT_NOISE = /Minified React error #(425|426|427)\b/;

function report(message: string, stack?: string, url?: string) {
  if (RECOVERABLE_REACT_NOISE.test(message)) return; // ضوضاء تعافٍ — لا تُسجل
  const key = `${message}|${url ?? ""}`;
  if (sent >= 20 || seen.has(key)) return; // لا ضوضاء ولا تكرار
  sent++;
  seen.add(key);
  try {
    void api
      .post("/error-logs/client", {
        message: message.slice(0, 1000),
        stack: (stack ?? "").slice(0, 8000),
        url: (url ?? window.location.pathname).slice(0, 300),
        source: "frontend",
      })
      .catch(() => {}); // فشل الإبلاغ لا يهم — لا حلقة
  } catch {
    // لا شيء: الإبلاغ اختياري بالكامل
  }
}

/** يُستدعى مرة عند تشغيل الواجهة (main.tsx) — يثبت المستمعين العالميين. */
export function initErrorReporting() {
  window.addEventListener("error", (e) => {
    report(e.message, e.error?.stack ?? undefined, window.location.pathname);
  });
  window.addEventListener("unhandledrejection", (e) => {
    const reason = e.reason as Error | string | undefined;
    report(
      typeof reason === "string" ? reason : reason?.message ?? String(reason),
      reason instanceof Error ? reason.stack : undefined,
      window.location.pathname,
    );
  });
}
