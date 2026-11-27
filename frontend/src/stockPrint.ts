export interface StockPrintDocument {
  title: string;
  reference: string;
  createdAt: string;
  branch: string;
  warehouse: string;
  sku: string;
  product: string;
  quantity: number;
  reason: string;
  unitCost?: string | null;
  totalCost?: string | null;
  serials?: string[];
  note?: string;
  items?: Array<{ sku: string; product: string; quantity: number; unitCost?: string | null; totalCost?: string | null }>;
}

export function createStockPrintTarget(): Window | null {
  const frame = document.createElement("iframe");
  frame.title = "مستند للطباعة";
  frame.setAttribute("aria-hidden", "true");
  Object.assign(frame.style, {
    position: "fixed", insetInlineEnd: "0", bottom: "0", width: "1px", height: "1px",
    border: "0", opacity: "0", pointerEvents: "none",
  });
  document.body.appendChild(frame);
  const printWindow = frame.contentWindow;
  printWindow?.addEventListener("afterprint", () => frame.remove(), { once: true });
  return printWindow;
}

const escapeHtml = (value: unknown) => String(value ?? "—").replace(/[&<>"']/g, (char) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[char]!));

export function printStockDocument(printWindow: Window | null, document: StockPrintDocument, showCost: boolean) {
  if (!printWindow) return false;
  const rows: Array<[string, string]> = [
    ["رقم الإذن", document.reference],
    ["التاريخ والوقت", new Date(document.createdAt).toLocaleString("ar-EG")],
    ["الفرع", document.branch],
    ["المخزن", document.warehouse],
  ];
  const items = document.items?.length ? document.items : [{ sku: document.sku, product: document.product, quantity: document.quantity, unitCost: document.unitCost, totalCost: document.totalCost }];
  if (items.length === 1) {
    rows.push(["كود الصنف", items[0].sku], ["الصنف", items[0].product], ["الكمية", new Intl.NumberFormat("ar-EG", { maximumFractionDigits: 3 }).format(items[0].quantity)]);
    if (showCost) rows.push(["تكلفة الوحدة", items[0].unitCost ?? "—"], ["الإجمالي بالتكلفة", items[0].totalCost ?? "—"]);
  }
  rows.push([document.title === "مخزون وارد" ? "السبب أو البيان" : "سبب الصرف أو البيان", document.reason || "—"]);
  if (document.serials?.length) rows.push(["الأرقام التسلسلية", document.serials.join("، ")]);
  if (document.note) rows.push(["ملاحظة", document.note]);
  printWindow.document.open();
  printWindow.document.write(`<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${escapeHtml(document.title)} — ${escapeHtml(document.reference)}</title><style>
    *{box-sizing:border-box}body{margin:0;padding:36px;color:#172033;font-family:Arial,"Noto Naskh Arabic",sans-serif;background:#fff}.sheet{max-width:780px;margin:0 auto;border:1px solid #d9e0ea;border-radius:14px;padding:32px}.top{display:flex;justify-content:space-between;align-items:flex-start;border-bottom:2px solid #1f6feb;padding-bottom:20px;margin-bottom:22px}.brand{font-size:13px;color:#667085}.brand strong{display:block;font-size:20px;color:#172033;margin-bottom:4px}.tag{background:#eef4ff;color:#1f5fc4;border-radius:20px;padding:7px 12px;font-weight:700;font-size:13px}.title{font-size:24px;margin:8px 0 0}.intro{color:#667085;font-size:13px;margin:7px 0 0}.grid{display:grid;grid-template-columns:1fr 1fr;border:1px solid #e3e8ef;border-radius:10px;overflow:hidden}.row{padding:13px 15px;border-bottom:1px solid #e3e8ef}.row:nth-child(odd){border-left:1px solid #e3e8ef}.row:nth-last-child(-n+2){border-bottom:0}.label{display:block;color:#778196;font-size:12px;margin-bottom:6px}.value{font-size:15px;font-weight:600;overflow-wrap:anywhere}.serials{margin-top:18px;padding:14px;border:1px solid #e3e8ef;border-radius:10px}.serials h2{font-size:14px;margin:0 0 8px}.serials p{direction:ltr;text-align:right;line-height:1.8;margin:0;overflow-wrap:anywhere}.sign{display:grid;grid-template-columns:1fr 1fr;gap:44px;margin-top:68px}.sign div{border-top:1px solid #98a2b3;padding-top:9px;text-align:center;color:#667085;font-size:13px}.foot{margin-top:28px;padding-top:12px;border-top:1px solid #e3e8ef;text-align:center;color:#98a2b3;font-size:11px}@page{size:A4;margin:12mm}@media print{body{padding:0}.sheet{border:0;border-radius:0;padding:10px;max-width:none}.tag{print-color-adjust:exact;-webkit-print-color-adjust:exact}}
  </style></head><body><main class="sheet"><header class="top"><div class="brand"><strong>MOZAD ERP</strong>مستند حركة مخزنية</div><div class="tag">${escapeHtml(document.title)}</div></header><h1 class="title">${escapeHtml(document.title)}</h1><p class="intro">بيانات المستند المسجل في النظام</p><section class="grid">${rows.map(([label, value]) => `<div class="row"><span class="label">${escapeHtml(label)}</span><span class="value">${escapeHtml(value)}</span></div>`).join("")}</section>${items.length > 1 ? `<section class="items"><h2>أصناف الإذن</h2><table><thead><tr><th>الكود</th><th>الصنف</th><th>الكمية</th>${showCost ? "<th>تكلفة الوحدة</th><th>الإجمالي</th>" : ""}</tr></thead><tbody>${items.map((item) => `<tr><td dir="ltr">${escapeHtml(item.sku)}</td><td>${escapeHtml(item.product)}</td><td>${escapeHtml(new Intl.NumberFormat("ar-EG", { maximumFractionDigits: 3 }).format(item.quantity))}</td>${showCost ? `<td>${escapeHtml(item.unitCost ?? "—")}</td><td>${escapeHtml(item.totalCost ?? "—")}</td>` : ""}</tr>`).join("")}</tbody></table></section>` : ""}${document.serials?.length ? `<section class="serials"><h2>الأرقام التسلسلية</h2><p>${escapeHtml(document.serials.join(" · "))}</p></section>` : ""}<section class="sign"><div>توقيع المستلم</div><div>اعتماد المسؤول</div></section><footer class="foot">تم إنشاء هذا المستند إلكترونيًا بواسطة MOZAD ERP</footer></main></body></html>`);
  printWindow.document.close();
  // الطباعة داخل iframe مخفي تتجنب حظر النوافذ المنبثقة وسياسة CSP للـ inline scripts.
  printWindow.setTimeout(() => {
    printWindow.focus();
    printWindow.print();
  }, 300);
  return true;
}
