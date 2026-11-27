/** مشتركات شاشة المدفوعات — نوع الطرف وتاريخ اليوم وطباعة المستندات المفلترة (مقسّم من Accounts.tsx). */

export type PartyKind = "customer" | "supplier";

/** YYYY-MM-DD in the browser's local calendar. */
export function today(): string {
  const d = new Date();
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export const pathOf = (kind: PartyKind) => (kind === "customer" ? "customers" : "suppliers");

/** مستند جاهز للمعاينة/الطباعة (نتيجة فلاتر التصنيفات). */
export interface FilterDoc {
  title: string;
  subtitle: string;
  headers: string[];
  rows: string[][];
  totalLabel: string;
  total: string;
}

export function printDoc(doc: FilterDoc) {
  const f = document.createElement("iframe"); f.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;"; document.body.appendChild(f); const w = f.contentWindow;
  if (!w) return;
  const rowsHtml = doc.rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("");
  w.document.write(`<!doctype html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>${doc.title}</title>
    <style>
      body { font-family: Tahoma, Arial, sans-serif; padding: 16px; }
      h1 { text-align: center; font-size: 20px; }
      h2 { text-align: center; font-weight: normal; font-size: 13px; color: #444; }
      table { width: 100%; border-collapse: collapse; margin-top: 12px; }
      th, td { border: 1px solid #999; padding: 6px 8px; text-align: center; font-size: 12px; }
      th { background: #eee; }
      tfoot td { font-weight: bold; background: #f3f4f6; }
    </style></head><body>
    <h1>${doc.title}</h1>
    <h2>${doc.subtitle}</h2>
    <table>
      <thead><tr>${doc.headers.map((h) => `<th>${h}</th>`).join("")}</tr></thead>
      <tbody>${rowsHtml || `<tr><td colspan="${doc.headers.length}">لا توجد بيانات</td></tr>`}</tbody>
      <tfoot><tr><td colspan="${doc.headers.length - 1}">${doc.totalLabel}</td><td>${doc.total}</td></tr></tfoot>
    </table>
    </body></html>`);
  w.document.close(); w.focus(); setTimeout(() => { try { w.print(); } catch { /* ignore */ } }, 400); w.addEventListener("afterprint", () => setTimeout(() => f.remove(), 500)); setTimeout(() => f.remove(), 120000);
}

