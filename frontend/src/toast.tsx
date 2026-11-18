/**
 * إشعارات منبثقة (toast) — بديل alert() المحجوب للخيط.
 * الاستخدام: استورد toast وادعُها من أي مكان: toast("تم الحفظ") أو toast("فشل", "error").
 * المضيف <ToastHost /> يُركَّب مرة واحدة في جذر App ويعرض الرسائل ثم يخفيها تلقائيًا.
 */
import React, { useEffect, useState } from "react";

export type ToastKind = "info" | "error";

type ToastItem = { id: number; msg: string; kind: ToastKind };

type Listener = (t: ToastItem) => void;

const listeners = new Set<Listener>();
let nextId = 1;

export function toast(msg: string, kind: ToastKind = "info"): void {
  const item: ToastItem = { id: nextId++, msg, kind };
  listeners.forEach((l) => l(item));
}

export function ToastHost(): React.ReactElement | null {
  const [items, setItems] = useState<ToastItem[]>([]);

  useEffect(() => {
    const add: Listener = (t) => {
      setItems((prev) => [...prev, t]);
      // الأخطاء تبقى أطول (رسائل التحقق من الـ API أحيانًا طويلة)
      const ttl = t.kind === "error" ? 6000 : 3500;
      window.setTimeout(() => {
        setItems((prev) => prev.filter((x) => x.id !== t.id));
      }, ttl);
    };
    listeners.add(add);
    return () => {
      listeners.delete(add);
    };
  }, []);

  if (items.length === 0) return null;
  return (
    <div className="toast-host" role="status" aria-live="polite">
      {items.map((t) => (
        <div key={t.id} className={`toast toast-${t.kind}`} onClick={() => setItems((prev) => prev.filter((x) => x.id !== t.id))}>
          {t.kind === "error" ? "⚠ " : "✓ "}{t.msg}
        </div>
      ))}
    </div>
  );
}
