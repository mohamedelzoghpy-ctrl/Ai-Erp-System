import { useRef, useState, type FormEvent } from "react";
import { toast } from "../toast";
import { api } from "../api";
import { useAuth } from "../auth";
import { useI18n } from "../i18n";
import { dateTime, METHOD_LABEL, money, num, type Bi } from "../format";

/** طرق الرد في المرتجعات — مع «آجل» (يُخصم كامل القيمة من رصيد الطرف). */
const RETURN_METHODS: Record<ReturnMethod, Bi> = { ...METHOD_LABEL, credit: { ar: "آجل", en: "Credit" } }; // Bi مستورد من format
type ReturnMethod = PaymentMethod | "credit";
import { useAction, useFetch, usePagedList } from "../hooks";
import type { Order, Party, PaymentMethod, Product, ReturnDoc, SalesRep, Warehouse } from "../types";
import { Alert, Empty, Field, Loading, Lookup, Modal, PageHeader, Pager } from "../ui";

/** تهريب HTML لقيم المستخدم قبل حقنها في نافذة الطباعة */
const esc = (s: unknown) => String(s ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch] || ch));

interface DialogCfg {
  returnPath: string;
  returnWord: string;
  refundLabel: string;
  priceField: "unit_cost" | "unit_price";
}

type ReturnKeyRef = { current: { fingerprint: string; key: string } | null };
function getReturnRequestKey(ref: ReturnKeyRef, payload: unknown): string {
  const fingerprint = JSON.stringify(payload);
  if (ref.current?.fingerprint === fingerprint) return ref.current.key;
  const key = crypto.randomUUID();
  ref.current = { fingerprint, key };
  return key;
}

/** Records a return against a confirmed sale / received purchase order. */
export function ReturnDialog({ cfg, order, onClose, onDone }: { cfg: DialogCfg; order: Order; onClose: () => void; onDone: () => void }) {
  const { t, lang } = useI18n();
  const idempotencyKey = useRef<{ fingerprint: string; key: string } | null>(null);
  const lines = order.items.map((i) => ({ item: i, left: i.quantity - (i.returned_quantity ?? 0), price: Number(i[cfg.priceField] ?? 0) }));
  const [qty, setQty] = useState<Record<number, string>>({});
  const [refund, setRefund] = useState("");
  const [method, setMethod] = useState<ReturnMethod>("cash");
  const [notes, setNotes] = useState("");
  const { busy, error, run } = useAction();

  const chosen = lines.filter((l) => Number(qty[l.item.id]) > 0);
  const total = chosen.reduce((s, l) => s + Number(qty[l.item.id]) * l.price, 0);
  const refundNum = refund === "" ? 0 : Number(refund);
  const valid = chosen.length > 0 && chosen.every((l) => Number.isInteger(Number(qty[l.item.id])) && Number(qty[l.item.id]) >= 1 && Number(qty[l.item.id]) <= l.left) && refundNum >= 0 && refundNum <= total + 1e-9;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!valid) return;
    const body = {
      order_id: order.id,
      items: chosen.map((l) => ({ order_item_id: l.item.id, quantity: Number(qty[l.item.id]) })),
      refund_amount: String(refundNum),
      method,
      notes: notes.trim() || null,
    };
    const requestKey = getReturnRequestKey(idempotencyKey, body);
    void run(async () => {
      await api.post(cfg.returnPath, body, { headers: { "Idempotency-Key": requestKey } });
      onDone();
    });
  };

  const isPurchaseReturn = cfg.priceField === "unit_cost";

  return (
    <Modal title={`${cfg.returnWord} — ${t("أمر ")}#${order.id}`} onClose={onClose} fullscreen={isPurchaseReturn} wide={!isPurchaseReturn}>
      <form onSubmit={submit} className={isPurchaseReturn ? "purchase-order-editor" : undefined}>
        <Alert>{error}</Alert>
        {isPurchaseReturn && <section className="quotation-editor" aria-label={t("بيانات مرتجع المشتريات")}>
          <header className="quotation-editor-head">
            <h2>{t("فاتورة مرتجع مشتريات")}</h2>
            <div>{t("رقم المرتجع: ")}<strong>{t("يُولَّد عند الحفظ")}</strong></div>
            <div>{t("التاريخ: ")}<strong>{dateTime(new Date().toISOString())}</strong></div>
          </header>
          <div className="quotation-editor-meta pos-document-meta">
            <div className="quotation-meta-column">
              <Field label={t("اسم المورد")}><input value={order.party_name ?? "—"} readOnly /></Field>
              <Field label={t("المخزن")}><input value={order.warehouse_id ? `#${order.warehouse_id}` : "—"} readOnly /></Field>
            </div>
            <div className="quotation-meta-column">
              <Field label={t("رقم فاتورة الشراء الأصلية")}><input value={`PO-${order.id}`} readOnly /></Field>
              <Field label={t("نوع المرتجع")}><input value={t("مرتجع مورد")} readOnly /></Field>
            </div>
          </div>
        </section>}
        {isPurchaseReturn ? (
          <div className="card card-pad pos-items-card purchase-order-items">
            <table className="lines">
              <thead><tr><th>{t("المنتج")}</th><th className="num">{t("المستلم")}</th><th className="num">{t("سبق إرجاعه")}</th><th style={{ width: 110 }}>{t("كمية المرتجع")}</th><th className="num">{t("القيمة")}</th></tr></thead>
              <tbody>{lines.map((l) => (
                <tr key={l.item.id}>
                  <td>{l.item.product_name ?? `#${l.item.product_id}`}</td>
                  <td className="num">{num(l.item.quantity)}</td>
                  <td className="num">{num(l.item.returned_quantity ?? 0)}</td>
                  <td><input type="number" min="1" max={l.left} step="1" disabled={l.left < 1} aria-label={`${t("كمية مرتجع ")}${l.item.product_name ?? l.item.product_id}`} value={qty[l.item.id] ?? ""} onChange={(e) => setQty((q) => ({ ...q, [l.item.id]: e.target.value }))} /></td>
                  <td className="num">{money((Number(qty[l.item.id]) || 0) * l.price)}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : (
          <table className="lines">
            <thead><tr><th>{t("المنتج")}</th><th className="num">{t("المباع/المستلم")}</th><th className="num">{t("سبق إرجاعه")}</th><th style={{ width: 110 }}>{t("كمية المرتجع")}</th><th className="num">{t("القيمة")}</th></tr></thead>
            <tbody>{lines.map((l) => (
              <tr key={l.item.id}>
                <td>{l.item.product_name ?? `#${l.item.product_id}`}</td>
                <td className="num">{num(l.item.quantity)}</td>
                <td className="num">{num(l.item.returned_quantity ?? 0)}</td>
                <td><input type="number" min="1" max={l.left} step="1" disabled={l.left < 1} aria-label={`${t("كمية مرتجع ")}${l.item.product_name ?? l.item.product_id}`} value={qty[l.item.id] ?? ""} onChange={(e) => setQty((q) => ({ ...q, [l.item.id]: e.target.value }))} /></td>
                <td className="num">{money((Number(qty[l.item.id]) || 0) * l.price)}</td>
              </tr>
            ))}</tbody>
          </table>
        )}
        {isPurchaseReturn ? (
          <section className="card card-pad pos-summary-card purchase-order-summary">
            <div className="purchase-cost-breakdown">
              <div className="pos-summary-total pos-summary-net"><span className="label">{t("إجمالي المرتجع")}</span><strong>{money(total)}</strong></div>
            </div>
            <div className="form-grid">
              <Field label={cfg.refundLabel} hint={`${t("الباقي (")}${money(Math.max(total - refundNum, 0))}${t(") يُخصم من الرصيد")}`}>
                <input dir="ltr" type="number" min="0" max={total || undefined} step="0.01" value={refund} placeholder="0" onChange={(e) => setRefund(e.target.value)} />
              </Field>
              <Field label={t("طريقة الرد")}>
                <select value={method} onChange={(e) => setMethod(e.target.value as ReturnMethod)}>
                  {Object.keys(RETURN_METHODS).map((m) => <option key={m} value={m}>{RETURN_METHODS[m as ReturnMethod][lang]}</option>)}
                </select>
              </Field>
            </div>
            <Field label={t("ملاحظات / سبب الإرجاع")}><textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
            <div className="pos-summary-actions">
              <button type="submit" className="btn btn-primary pos-summary-primary" disabled={busy || !valid}>{busy ? t("جارٍ الحفظ…") : t("حفظ مرتجع المشتريات")}</button>
              <button type="button" className="btn" onClick={onClose}>{t("إلغاء")}</button>
            </div>
          </section>
        ) : (
          <>
            <div className="total-row"><span>{t("إجمالي المرتجع")}</span><span>{money(total)}</span></div>
            <div className="form-grid">
              <Field label={cfg.refundLabel} hint={`${t("الباقي (")}${money(Math.max(total - refundNum, 0))}${t(") يُخصم من الرصيد")}`}>
                <input dir="ltr" type="number" min="0" max={total || undefined} step="0.01" value={refund} placeholder="0" onChange={(e) => setRefund(e.target.value)} />
              </Field>
              <Field label={t("طريقة الرد")}>
                <select value={method} onChange={(e) => setMethod(e.target.value as ReturnMethod)}>
                  {Object.keys(RETURN_METHODS).map((m) => <option key={m} value={m}>{RETURN_METHODS[m as ReturnMethod][lang]}</option>)}
                </select>
              </Field>
            </div>
            <Field label={t("ملاحظات / سبب الإرجاع")}><textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
            <p className="muted" style={{ fontSize: 13, marginTop: 0 }}>{t("المرتجع نهائي ولا يمكن تعديله أو إلغاؤه بعد الحفظ؛ يتم تحديث المخزون والرصيد فوراً.")}</p>
            <div className="form-actions">
              <button type="submit" className="btn btn-primary" disabled={busy || !valid}>{busy ? t("جارٍ الحفظ…") : t("تسجيل المرتجع")}</button>
              <button type="button" className="btn" onClick={onClose}>{t("إلغاء")}</button>
            </div>
          </>
        )}
      </form>
    </Modal>
  );
}

/** List of returns. With `lockKind` the page is dedicated to one direction (no tabs). */
export default function Returns({ defaultKind = "sales", lockKind }: { defaultKind?: "sales" | "purchase"; lockKind?: "sales" | "purchase" }) {
  const { t, lang } = useI18n();
  const { can } = useAuth();
  const [kindState, setKindState] = useState<"sales" | "purchase">(lockKind ?? defaultKind);
  const kind = lockKind ?? kindState;
  const setKind = setKindState;
  const [search, setSearch] = useState("");
  const list = usePagedList<ReturnDoc>(kind === "sales" ? "/sales-returns" : "/purchase-returns", { search: search.trim() });
  const warehouses = useFetch(() => api.get<Warehouse[]>("/warehouses?limit=500"), "returns-whs");
  const [open, setOpen] = useState<ReturnDoc | null>(null);
  const [editing, setEditing] = useState<ReturnDoc | null>(null);
  const [creating, setCreating] = useState(false);

  return (
    <>
      <PageHeader title={lockKind ? (lockKind === "sales" ? t("returns.sales") : t("returns.purchases")) : t("returns.title")}>
        {list.data && list.data.length > 0 && (
          <button className="btn-print pill-lg" onClick={() => {
            const f = document.createElement("iframe"); f.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;"; document.body.appendChild(f); const w = f.contentWindow;
            if (!w) return;
            const printRows = list.data ?? [];
            const listTitle = kind === "purchase" ? t("بيان مرتجعات المشتريات") : t("بيان مرتجعات المبيعات");
            const prefix = kind === "purchase" ? "PR" : "SR";
            const rowsHtml = printRows.map((r) => `
              <tr>
                <td>${esc(`${prefix}-${r.id}`)}</td>
                <td>${esc(dateTime(r.created_at))}</td>
                <td>${r.order_id ? esc(`#${r.order_id}`) : t("مرتجع حر")}</td>
                <td>${esc(r.party_name ?? "—")}</td>
                <td>${esc(money(r.total_amount))}</td>
                <td>${esc(money(r.refund_amount))}</td>
                <td>${esc(r.notes ?? "—")}</td>
              </tr>`).join("");
            const totalSum = printRows.reduce((s, r) => s + Number(r.total_amount), 0);
            w.document.write(`<!doctype html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>${esc(listTitle)}</title>
              <style>
                body { font-family: Tahoma, Arial, sans-serif; padding: 16px; }
                h1 { text-align: center; }
                .muted { color: #666; text-align: center; }
                table { width: 100%; border-collapse: collapse; }
                th, td { border: 1px solid #999; padding: 6px 8px; text-align: center; }
                th { background: #eee; }
                .total { text-align: center; font-weight: bold; margin-top: 12px; }
              </style></head><body>
              <h1>${esc(listTitle)}</h1>
              <p class="muted">${esc(t("عدد المستندات: "))}${printRows.length} · ${esc(dateTime(new Date().toISOString()))}</p>
              <table>
                <thead><tr><th>${t("الرقم")}</th><th>${t("التاريخ")}</th><th>${t("الأمر")}</th><th>${kind === "sales" ? t("العميل") : t("المورد")}</th><th>${t("الإجمالي")}</th><th>${t("رد نقدي")}</th><th>${t("ملاحظات")}</th></tr></thead>
                <tbody>${rowsHtml}</tbody>
              </table>
              <p class="total">${t("إجمالي المرتجعات: ")}${money(totalSum)}</p>
              </body></html>`);
            w.document.close(); w.focus(); setTimeout(() => { try { w.print(); } catch { /* ignore */ } }, 400); w.addEventListener("afterprint", () => setTimeout(() => f.remove(), 500)); setTimeout(() => f.remove(), 120000);
          }}>
            {t("طباعة")}
          </button>
        )}
        <button className="btn btn-primary btn-page-primary" onClick={() => setCreating(true)}>{t("+ تسجيل مرتجع جديد")}</button>
      </PageHeader>
      <div className="orders-toolbar transaction-search-toolbar">
        <label className="orders-search transaction-search">
          <span aria-hidden="true">⌕</span>
          <input
            type="search"
            placeholder={kind === "sales" ? t("ابحث في مرتجعات المبيعات والعميل…") : t("ابحث في مرتجعات المشتريات والمورد…")}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
        <span className="orders-toolbar-count">
          {t("الإجمالي")}
          <b>{list.total}</b>
        </span>
      </div>
      {!lockKind && (
        <div className="tabs" role="tablist">
          {(["sales", "purchase"] as const).map((k) => (
            <button key={k} role="tab" aria-selected={kind === k} className={`tab${kind === k ? " active" : ""}`} onClick={() => setKind(k)}>
              {k === "sales" ? t("returns.sales") : t("returns.purchases")}
            </button>
          ))}
        </div>
      )}
      <p className="muted" style={{ marginTop: 0 }} dir="rtl">
        {kind === "purchase"
          ? t("اضغط «تسجيل مرتجع جديد»، اختر المخزن والمنتجات المرتجعة وسجل المرتجع مباشرة — بدون الحاجة لأمر شراء أصلي.")
          : t("اضغط «تسجيل مرتجع جديد»، اختر الأمر البيع الأصلي وسجل المرتجع من هنا مباشرة — أو افتح الفاتورة من «نقطة البيع» أو «مسودة المبيعات».")}
      </p>
      <Alert>{list.error}</Alert>
      <div className="card table-wrap">
        {list.loading && !list.data ? (
          <Loading />
        ) : list.data && list.data.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>{t("الرقم")}</th>
                <th>{t("التاريخ")}</th>
                <th>{t("الأمر")}</th>
                <th>{kind === "sales" ? t("العميل") : t("المورد")}</th>
                <th className="num">{t("الإجمالي")}</th>
                <th className="num">{t("رد نقدي")}</th>
                <th>{t("ملاحظات")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {list.data.map((r) => (
                <tr key={r.id}>
                  <td dir="ltr">
                    {kind === "sales" ? "SR" : "PR"}-{r.id}
                  </td>
                  <td>{dateTime(r.created_at)}</td>
                  <td>{r.order_id ? `#${r.order_id}` : t("مرتجع حر")}</td>
                  <td>{r.party_name ?? "—"}</td>
                  <td className="num">{money(r.total_amount)}</td>
                  <td className="num">{Number(r.refund_amount) ? money(r.refund_amount) : "—"}</td>
                  <td>{r.notes ?? ""}</td>
                  <td className="actions">
                    <button className="btn-view" onClick={() => setOpen(r)}>
                      {t("عرض")}
                    </button>
                    {kind === "sales" && (
                      <>
                        {can("sales.return.update") && <button className="btn-edit" disabled={Number(r.refund_amount) > 0}
                          title={Number(r.refund_amount) > 0 ? t("مرتجع له مردود نقدي لا يمكن تعديله") : t("تعديل كميات المرتجع")}
                          onClick={() => setEditing(r)}>
                          {t("تعديل")}
                        </button>}
                        {can("sales.return.delete") && <button className="btn-delete" disabled={Number(r.refund_amount) > 0}
                          title={Number(r.refund_amount) > 0 ? t("للمرجع مردود نقدي مُسجَّل — لا يمكن حذفه") : t("حذف مع عكس المخزون والقيود")}
                          onClick={async () => {
                            if (!confirm(`${t("حذف المرتجع")} SR-${r.id}؟ ${t("سيُخصم المخزون ويُرحَّل قيد عكسي — ")}${t("لا يمكن التراجع.")}`)) return;
                            try {
                              await api.del(`/sales-returns/${r.id}`);
                              list.reload();
                              if (open?.id === r.id) setOpen(null);
                            } catch (e) { toast((e as Error).message, "error"); }
                          }}>
                          {t("حذف")}
                        </button>}
                      </>
                    )}
                    {kind === "purchase" && (
                      <>
                        {can("purchasing.return.update") && <button className="btn-edit" disabled={Number(r.refund_amount) > 0}
                          title={Number(r.refund_amount) > 0 ? t("مرتجع له مردود نقدي لا يمكن تعديله") : t("تعديل بنود المرتجع وكمياته وتكلفته")}
                          onClick={() => setEditing(r)}>
                          {t("تعديل")}
                        </button>}
                        <button className="btn-delete" disabled={Number(r.refund_amount) > 0}
                          title={Number(r.refund_amount) > 0 ? t("للمرجع مردود نقدي مُسجَّل — لا يمكن حذفه") : t("حذف مع إرجاع المخزون وقيد عكسي")}
                          onClick={async () => {
                            if (!confirm(`${t("حذف المرتجع")} PR-${r.id}؟ ${t("سيُرجع المخزون ويُرحَّل قيد عكسي — ")}${t("لا يمكن التراجع.")}`)) return;
                            try {
                              await api.del(`/purchase-returns/${r.id}`);
                              list.reload();
                            } catch (e) { toast((e as Error).message, "error"); }
                          }}>
                          {t("حذف")}
                        </button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{search.trim() ? t("لا نتائج مطابقة") : t("returns.empty")}</Empty>
        )}
        <Pager list={list} />
      </div>
      {open && (
        kind === "purchase" ? (
          <Modal title={`PR-${open.id} — ${open.party_name ?? ""}`} onClose={() => setOpen(null)} fullscreen>
            <div className="purchase-order-editor">
              <section className="quotation-editor" aria-label={t("بيانات مرتجع المشتريات")}>
                <header className="quotation-editor-head">
                  <h2>{t("فاتورة مرتجع مشتريات")}</h2>
                  <div>{t("رقم المرتجع: ")}<strong>PR-{open.id}</strong>{open.order_id ? ` · ${t("الأمر")} #${open.order_id}` : ""}</div>
                  <div>{t("التاريخ: ")}<strong>{dateTime(open.created_at)}</strong></div>
                </header>
                <div className="quotation-editor-meta pos-document-meta">
                  <div className="quotation-meta-column">
                    <Field label={t("اسم المورد")}>
                      <input readOnly value={open.party_name ?? "—"} />
                    </Field>
                    <Field label={t("اسم المخزن")}>
                      <input readOnly value={(warehouses.data ?? []).find((w) => w.id === open.warehouse_id)?.name ?? `#${open.warehouse_id}`} />
                    </Field>
                  </div>
                  <div className="quotation-meta-column">
                    <Field label={t("نوع المرتجع")}>
                      <input readOnly value={open.order_id ? t("مرتجع على أمر شراء") : t("مرتجع مورد — بدون فاتورة شراء")} />
                    </Field>
                    <Field label={t("طريقة الرد")}>
                      <input readOnly value={RETURN_METHODS[open.method as ReturnMethod]?.[lang] ?? open.method} />
                    </Field>
                  </div>
                </div>
              </section>

              <div className="card card-pad pos-items-card purchase-order-items">
                <table className="lines">
                  <thead>
                    <tr>
                      <th>{t("المنتج")}</th>
                      <th style={{ width: 90 }} className="num">{t("الكمية")}</th>
                      <th style={{ width: 130 }} className="num">{t("تكلفة الوحدة")}</th>
                      <th className="num">{t("الإجمالي")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {open.items.map((i) => (
                      <tr key={i.id}>
                        <td>{i.product_name ?? `#${i.product_id}`}</td>
                        <td className="num">{num(i.quantity)}</td>
                        <td className="num">{money(i.unit_price)}</td>
                        <td className="num">{money(Number(i.unit_price) * i.quantity)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <section className="card card-pad pos-summary-card purchase-order-summary">
                <div className="purchase-cost-breakdown">
                  <div className="pos-summary-total">
                    <span className="label">{t("إجمالي المرتجع")}</span>
                    <strong>{money(open.total_amount)}</strong>
                  </div>
                  <div className="pos-summary-total">
                    <span className="label">{t("المستلم نقداً من المورد")}</span>
                    <strong>{money(open.refund_amount)}</strong>
                  </div>
                  <div className="pos-summary-total pos-summary-net">
                    <span className="label">{t("المُخصم من رصيد المورد")}</span>
                    <strong>{money(Math.max(Number(open.total_amount) - Number(open.refund_amount), 0))}</strong>
                  </div>
                </div>
                {open.notes && (
                  <Field label={t("ملاحظات / سبب الإرجاع")}>
                    <textarea readOnly rows={2} value={open.notes} />
                  </Field>
                )}
                <div className="form-actions" style={{ marginBottom: 0 }}>
                  <button className="btn-print pill-lg" onClick={async () => {
                    try { await api.printPdf(`/purchase-returns/${open.id}/pdf`); } catch (e) { toast((e as Error).message, "error"); }
                  }}>
                    {t("طباعة")}
                  </button>
                  <button className="btn" onClick={async () => {
                    try { await api.download(`/purchase-returns/${open.id}/pdf`, `purchase-return-PR-${open.id}.pdf`); } catch (e) { toast((e as Error).message, "error"); }
                  }}>
                    ⬇ {t("تنزيل PDF")}
                  </button>
                </div>
              </section>
            </div>
          </Modal>
        ) : (
          <Modal title={`SR-${open.id} — ${open.party_name ?? ""}`} onClose={() => setOpen(null)} fullscreen>
            <div className="purchase-order-editor">
              <section className="quotation-editor" aria-label={t("بيانات مرتجع المبيعات")}>
                <header className="quotation-editor-head">
                  <h2>{t("فاتورة مرتجع مبيعات")}</h2>
                  <div>{t("رقم المرتجع: ")}<strong>SR-{open.id}</strong>{open.order_id ? ` · ${t("الأمر")} #${open.order_id}` : ""}</div>
                  <div>{t("التاريخ: ")}<strong>{dateTime(open.created_at)}</strong></div>
                </header>
                <div className="quotation-editor-meta pos-document-meta">
                  <div className="quotation-meta-column">
                    <Field label={t("اسم العميل")}>
                      <input readOnly value={open.party_name ?? "—"} />
                    </Field>
                    <Field label={t("اسم المخزن")}>
                      <input readOnly value={(warehouses.data ?? []).find((w) => w.id === open.warehouse_id)?.name ?? `#${open.warehouse_id}`} />
                    </Field>
                    {open.rep_name != null && (
                      <Field label={t("مندوب المبيعات")}>
                        <input readOnly value={open.rep_name} />
                      </Field>
                    )}
                  </div>
                  <div className="quotation-meta-column">
                    <Field label={t("نوع المرتجع")}>
                      <input readOnly value={open.order_id ? t("مرتجع على أمر بيع") : t("مرتجع حر — بدون أمر بيع")} />
                    </Field>
                    <Field label={t("طريقة الرد")}>
                      <input readOnly value={RETURN_METHODS[open.method as ReturnMethod]?.[lang] ?? open.method} />
                    </Field>
                  </div>
                </div>
              </section>

              <div className="card card-pad pos-items-card purchase-order-items">
                <table className="lines">
                  <thead>
                    <tr>
                      <th>{t("المنتج")}</th>
                      <th style={{ width: 90 }} className="num">{t("الكمية")}</th>
                      <th style={{ width: 130 }} className="num">{t("سعر البيع")}</th>
                      <th className="num">{t("الإجمالي")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {open.items.map((i) => (
                      <tr key={i.id}>
                        <td>{i.product_name ?? `#${i.product_id}`}</td>
                        <td className="num">{num(i.quantity)}</td>
                        <td className="num">{money(i.unit_price)}</td>
                        <td className="num">{money(Number(i.unit_price) * i.quantity)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <section className="card card-pad pos-summary-card purchase-order-summary">
                <div className="purchase-cost-breakdown">
                  <div className="pos-summary-total">
                    <span className="label">{t("إجمالي المرتجع")}</span>
                    <strong>{money(open.total_amount)}</strong>
                  </div>
                  <div className="pos-summary-total">
                    <span className="label">{t("المردود نقداً للعميل")}</span>
                    <strong>{money(open.refund_amount)}</strong>
                  </div>
                  <div className="pos-summary-total pos-summary-net">
                    <span className="label">{t("المُضاف لرصيد العميل")}</span>
                    <strong>{money(Math.max(Number(open.total_amount) - Number(open.refund_amount), 0))}</strong>
                  </div>
                </div>
                {open.notes && (
                  <Field label={t("ملاحظات / سبب الإرجاع")}>
                    <textarea readOnly rows={2} value={open.notes} />
                  </Field>
                )}
                <div className="form-actions" style={{ marginBottom: 0 }}>
                  <button className="btn-print pill-lg" onClick={async () => {
                    try { await api.printPdf(`/sales-returns/${open.id}/pdf`); } catch (e) { toast((e as Error).message, "error"); }
                  }}>
                    {t("طباعة")}
                  </button>
                  <button className="btn" onClick={async () => {
                    try { await api.download(`/sales-returns/${open.id}/pdf`, `sales-return-SR-${open.id}.pdf`); } catch (e) { toast((e as Error).message, "error"); }
                  }}>
                    ⬇ {t("تنزيل PDF")}
                  </button>
                </div>
              </section>
            </div>
          </Modal>
        )
      )}

      {creating && (
        kind === "purchase"
          ? <PurchaseReturnEditor onClose={() => setCreating(false)} onDone={() => { setCreating(false); list.reload(); }} />
          : <FreeReturnDialog onClose={() => setCreating(false)} onDone={() => { setCreating(false); list.reload(); }} />
      )}
      {editing && (
        kind === "purchase"
          ? <PurchaseReturnEditDialog ret={editing} onClose={() => setEditing(null)} onDone={() => { setEditing(null); list.reload(); }} />
          : <SalesReturnEditDialog ret={editing} onClose={() => setEditing(null)} onDone={(updated) => { setEditing(null); list.reload(); setOpen(updated); }} />
      )}
    </>
  );
}

/** تعديل مرتجع شراء: إدارة البنود والكميات والتكلفة مع بقاء رقم المستند ثابتًا. */
function PurchaseReturnEditDialog({ ret, onClose, onDone }: { ret: ReturnDoc; onClose: () => void; onDone: () => void }) {
  const { t } = useI18n();
  const { busy, error, run } = useAction();
  type EditLine = { key: number; return_item_id?: number; order_item_id?: number; product_id?: number; product_name: string; quantity: string; unit_price: string };
  const order = useFetch(() => ret.order_id ? api.get<Order>(`/purchase-orders/${ret.order_id}`) : Promise.resolve(null), `purchase-return-order-${ret.order_id ?? "none"}`);
  const products = useFetch(() => ret.order_id ? Promise.resolve([] as Product[]) : api.get<Product[]>("/products?limit=500"), `purchase-return-products-${ret.order_id ?? "standalone"}`);
  const [lines, setLines] = useState<EditLine[]>(() => ret.items.map((i) => ({
    key: i.id, return_item_id: i.id, order_item_id: i.order_item_id ?? undefined, product_id: i.product_id,
    product_name: i.product_name ?? `#${i.product_id}`, quantity: String(Number(i.quantity)), unit_price: String(Number(i.unit_price)),
  })));
  const [notes, setNotes] = useState(ret.notes ?? "");
  const total = lines.reduce((s, l) => s + (Number(l.unit_price) || 0) * (Number(l.quantity) || 0), 0);
  const invalid = lines.length === 0 || lines.some((l) => !Number.isFinite(Number(l.quantity)) || Number(l.quantity) <= 0 || !Number.isFinite(Number(l.unit_price)) || Number(l.unit_price) < 0 || (!l.return_item_id && (ret.order_id ? !l.order_item_id : !l.product_id)));
  const patch = (key: number, change: Partial<EditLine>) => setLines((current) => current.map((line) => line.key === key ? { ...line, ...change } : line));
  const addLine = () => setLines((current) => [...current, { key: Date.now() + Math.random(), product_name: "", quantity: "1", unit_price: "0" }]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (invalid) return;
    void run(async () => {
      await api.put(`/purchase-returns/${ret.id}`, {
        items: lines.map((line) => ({
          ...(line.return_item_id ? { return_item_id: line.return_item_id } : {}),
          ...(line.order_item_id ? { order_item_id: line.order_item_id } : {}),
          ...(!ret.order_id && line.product_id ? { product_id: line.product_id } : {}),
          quantity: Number(line.quantity), unit_price: Number(line.unit_price),
        })),
        notes: notes.trim() || null,
      });
      toast(`${t("تم تحديث المرتجع")} PR-${ret.id} ${t("بنفس الرقم")}`);
      onDone();
    });
  };

  return (
    <Modal title={`${t("تعديل المرتجع")} PR-${ret.id} — ${ret.party_name ?? ""}`} onClose={onClose} wide>
      <form onSubmit={submit}>
        <Alert>{error || order.error || products.error}</Alert>
        <div className="table-wrap">
          <table>
            <thead><tr><th>{t("returns.product")}</th><th className="num">{t("returns.qty")}</th><th className="num">{t("returns.price")}</th><th className="num">{t("returns.value")}</th><th /></tr></thead>
            <tbody>
              {lines.map((line) => (
                <tr key={line.key}>
                  <td>
                    {line.return_item_id ? line.product_name : ret.order_id ? (
                      <select value={line.order_item_id ?? ""} onChange={(e) => {
                        const source = order.data?.items.find((item) => item.id === Number(e.target.value));
                        patch(line.key, { order_item_id: source?.id, product_id: source?.product_id, product_name: source?.product_name ?? "", unit_price: source?.unit_cost ? String(Number(source.unit_cost)) : line.unit_price });
                      }} aria-label={t("returns.product")} required>
                        <option value="">{t("— اختر بند فاتورة الشراء —")}</option>
                        {(order.data?.items ?? []).map((item) => <option key={item.id} value={item.id}>{item.product_name ?? `#${item.product_id}`} · {t("المستلم ")}{item.received_quantity ?? item.quantity}</option>)}
                      </select>
                    ) : (
                      <select value={line.product_id ?? ""} onChange={(e) => {
                        const product = products.data?.find((item) => item.id === Number(e.target.value));
                        patch(line.key, { product_id: product?.id, product_name: product?.name ?? "", unit_price: product ? String(Number(product.cost_price)) : line.unit_price });
                      }} aria-label={t("returns.product")} required>
                        <option value="">{t("— اختر الصنف —")}</option>
                        {(products.data ?? []).map((product) => <option key={product.id} value={product.id}>{product.name} ({product.sku})</option>)}
                      </select>
                    )}
                  </td>
                  <td className="num"><input type="number" min="1" step="0.001" style={{ width: 100 }} value={line.quantity} onChange={(e) => patch(line.key, { quantity: e.target.value })} aria-label={`${t("الكمية")} ${line.product_name}`} /></td>
                  <td className="num"><input dir="ltr" type="number" min="0" step="0.01" style={{ width: 110 }} value={line.unit_price} onChange={(e) => patch(line.key, { unit_price: e.target.value })} aria-label={`${t("returns.price")} ${line.product_name}`} /></td>
                  <td className="num">{money((Number(line.unit_price) || 0) * (Number(line.quantity) || 0))}</td>
                  <td><button type="button" className="icon-btn" disabled={lines.length <= 1} onClick={() => setLines((current) => current.filter((item) => item.key !== line.key))} aria-label={t("حذف السطر")}>✕</button></td>
                </tr>
              ))}
            </tbody>
          </table>
          <button type="button" className="btn btn-sm" onClick={addLine}>{t("+ إضافة صنف")}</button>
        </div>
        <p className="muted" style={{ fontSize: 13, margin: "8px 0 0" }}>{t("الإجمالي الجديد: ")}<b>{money(total)}</b> · {t("سيتم تحديث المخزون واللوطات والقيود فور الحفظ.")}</p>
        <Field label={t("ملاحظات")}><textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
        <div className="form-actions">
          <button type="submit" className="btn btn-primary" disabled={busy || invalid || order.loading || products.loading}>{busy ? t("جارٍ الحفظ…") : t("حفظ التعديلات")}</button>
          <button type="button" className="btn" onClick={onClose}>{t("إلغاء")}</button>
        </div>
      </form>
    </Modal>
  );
}

/** تعديل مرتجع بيع: الكميات والملاحظات فقط — الأسعار لا تُمس.
 *  الحفظ يطبّق فرق المخزون فورًا (الزيادة إدخال إضافي والنقص خروج بـFEFO بفحص أرصدة) ويُعكس القيد ويُعاد ترحيله — بنفس الرقم.
 *  المرتجعات ذات المردود النقدي ممنوعة من التعديل (الزر معطَّل في الجدول والخادم يرفض بـ409). */
function SalesReturnEditDialog({ ret, onClose, onDone }: { ret: ReturnDoc; onClose: () => void; onDone: (updated: ReturnDoc) => void }) {
  const { t } = useI18n();
  const { busy, error, run } = useAction();
  const [qtys, setQtys] = useState<Record<number, string>>(() =>
    Object.fromEntries(ret.items.map((i) => [i.id, String(Number(i.quantity))])),
  );
  const [notes, setNotes] = useState(ret.notes ?? "");
  const lines = ret.items.map((i) => ({ i, qty: Number(qtys[i.id] ?? "0") }));
  const invalid = lines.some((l) => !Number.isFinite(l.qty) || l.qty < 1);
  const total = lines.reduce((s, l) => s + (Number(l.i.unit_price) || 0) * (Number.isFinite(l.qty) ? l.qty : 0), 0);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (invalid) return;
    void run(async () => {
      const updated = await api.put<ReturnDoc>(`/sales-returns/${ret.id}`, {
        items: lines.map((l) => ({ return_item_id: l.i.id, quantity: l.qty })),
        notes: notes.trim() || null,
      });
      toast(`${t("تم تحديث المرتجع")} SR-${ret.id} ${t("بنفس الرقم")}`);
      onDone(updated);
    });
  };

  return (
    <Modal title={`${t("تعديل المرتجع")} SR-${ret.id} — ${ret.party_name ?? ""}`} onClose={onClose}>
      <form onSubmit={submit}>
        <Alert>{error}</Alert>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("returns.product")}</th>
                <th className="num">{t("returns.qty")}</th>
                <th className="num">{t("returns.price")}</th>
                <th className="num">{t("returns.value")}</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((l) => (
                <tr key={l.i.id}>
                  <td>{l.i.product_name ?? `#${l.i.product_id}`}</td>
                  <td className="num">
                    <input type="number" min="1" step="0.001" style={{ width: 100 }}
                      value={qtys[l.i.id] ?? ""}
                      aria-label={`${t("الكمية")} ${l.i.product_name ?? l.i.product_id}`}
                      onChange={(e) => setQtys((q) => ({ ...q, [l.i.id]: e.target.value }))} />
                  </td>
                  <td className="num">{money(l.i.unit_price)}</td>
                  <td className="num">{money((Number(l.i.unit_price) || 0) * (Number.isFinite(l.qty) ? l.qty : 0))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="muted" style={{ fontSize: 13, margin: "8px 0 0" }}>
          {t("الإجمالي الجديد: ")}<b>{money(total)}</b> · {t("تعديل الكميات يطبَّق على المخزون والدفاتر فور الحفظ.")}
        </p>
        <Field label={t("ملاحظات")}>
          <textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        <div className="form-actions">
          <button type="submit" className="btn btn-primary" disabled={busy || invalid}>
            {busy ? t("جارٍ الحفظ…") : t("حفظ التعديلات")}
          </button>
          <button type="button" className="btn" onClick={onClose}>{t("إلغاء")}</button>
        </div>
      </form>
    </Modal>
  );
}

/** مرتبج مبيعات حر (بدون أمر بيع) — بنفس شكل «فاتورة بيع جديدة». */
function FreeReturnDialog({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const { t, lang } = useI18n();
  const idempotencyKey = useRef<{ fingerprint: string; key: string } | null>(null);
  const warehouses = useFetch(() => api.get<Warehouse[]>("/warehouses?limit=500"), "sales-return-whs");
  const reps = useFetch(() => api.get<SalesRep[]>("/reps?active_only=true"), "sales-return-reps");
  interface Line { key: number; product: Product | null; qty: string; price: string; }
  let lineKey = 100;
  const newLine = (): Line => ({ key: ++lineKey, product: null, qty: "1", price: "" });
  const [lines, setLines] = useState<Line[]>([{ key: 1, product: null, qty: "1", price: "" }]);
  const [party, setParty] = useState<Party | null>(null);
  const [warehouse, setWarehouse] = useState("");
  const [repId, setRepId] = useState("");
  const [refund, setRefund] = useState("");
  const [method, setMethod] = useState<ReturnMethod>("cash");
  const [notes, setNotes] = useState("");
  const { busy, error, run } = useAction();

  const patch = (key: number, change: Partial<Line>) => setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...change } : l)));
  const pickProduct = (key: number, p: Product | null) => patch(key, { product: p, price: p ? String(Number(p.sale_price)) : "" });
  const pickedLines = lines.filter((l) => l.product && Number(l.qty) > 0);
  const total = pickedLines.reduce((s, l) => s + Number(l.price || l.product?.sale_price || 0) * Number(l.qty), 0);
  const refundNum = refund === "" ? 0 : Number(refund);
  const valid = !!warehouse && pickedLines.length > 0 && pickedLines.every((l) => Number.isInteger(Number(l.qty)) && Number(l.qty) > 0 && Number(l.price || l.product?.sale_price || 0) >= 0) && refundNum >= 0 && refundNum <= total + 1e-9;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!valid) return;
    const body = {
      order_id: null,
      customer_id: party?.id ?? null,
      warehouse_id: Number(warehouse),
      rep_id: repId === "" ? null : Number(repId),
      items: pickedLines.map((l) => ({ product_id: l.product!.id, quantity: Number(l.qty), unit_price: l.price === "" ? null : Number(l.price) })),
      refund_amount: String(refundNum),
      method,
      notes: notes.trim() || null,
    };
    const requestKey = getReturnRequestKey(idempotencyKey, body);
    void run(async () => {
      await api.post("/sales-returns", body, { headers: { "Idempotency-Key": requestKey } });
      onDone();
    });
  };

  return (
    <Modal title={t("مرتجع مبيعات — بدون أمر بيع")} onClose={onClose} fullscreen>
      <form onSubmit={submit} className="purchase-order-editor">
        <Alert>{error}</Alert>
        <section className="quotation-editor" aria-label={t("بيانات مرتجع المبيعات")}>
          <header className="quotation-editor-head">
            <h2>{t("فاتورة مرتجع مبيعات")}</h2>
            <div>{t("رقم المرتجع: ")}<strong>{t("يُولَّد عند الحفظ")}</strong></div>
            <div>{t("التاريخ: ")}<strong>{dateTime(new Date().toISOString())}</strong></div>
          </header>
          <div className="quotation-editor-meta pos-document-meta">
            <div className="quotation-meta-column">
              <Field label={t("العميل")} hint={t("اختياري — بدون عميل لن يؤثر رصيد أي عميل")}>
                <Lookup<Party> path="/customers" params={{ is_active: true }} value={party} onChange={setParty} label={(x) => x.name} placeholder={t("ابحث عن عميل…")} autoFocus />
              </Field>
              <Field label={t("اسم المخزن")} hint={t("تُضاف الكميات للمخزن المختار")}>
                <select value={warehouse} onChange={(e) => setWarehouse(e.target.value)} required aria-label={t("اسم المخزن")}>
                  <option value="">{t("— اختر المخزن —")}</option>
                  {(warehouses.data ?? []).filter((w) => w.is_active).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
                </select>
              </Field>
            </div>
            <div className="quotation-meta-column">
              <Field label={t("مندوب المبيعات")} hint={t("اختياري — المندوب المسجل على المرتجع")}>
                <select value={repId} onChange={(e) => setRepId(e.target.value)} aria-label={t("مندوب المبيعات")}>
                  <option value="">{t("— بدون مندوب —")}</option>
                  {(reps.data ?? []).filter((r) => r.is_active).map((r) => (<option key={r.id} value={r.id}>{r.name}</option>))}
                </select>
              </Field>
              <Field label={t("نوع المرتجع")}>
                <input value={t("مرتجع عميل — بدون فاتورة بيع")} readOnly aria-label={t("نوع المرتجع")} />
              </Field>
            </div>
          </div>
        </section>

        <div className="card card-pad pos-items-card purchase-order-items">
          <table className="lines">
            <thead>
              <tr>
                <th>{t("المنتج")}</th>
                <th style={{ width: 90 }}>{t("الكمية")}</th>
                <th style={{ width: 130 }}>{t("سعر الوحدة")}</th>
                <th className="num" style={{ width: 130 }}>{t("الإجمالي")}</th>
                <th style={{ width: 36 }} />
              </tr>
            </thead>
            <tbody>
              {lines.map((l) => {
                const p = l.product;
                return (
                  <tr key={l.key}>
                    <td>
                      <Lookup<Product>
                        path="/products"
                        params={{ is_active: true }}
                        value={l.product}
                        onChange={(x) => pickProduct(l.key, x)}
                        label={(x) => `${x.name} (${x.sku})`}
                        text={(x) => `${x.name} (${x.sku})`}
                        placeholder={t("ابحث بالاسم أو الكود…")}
                      />
                    </td>
                    <td>
                      <input type="number" min="1" step="1" value={l.qty} onChange={(e) => patch(l.key, { qty: e.target.value })} aria-label={t("الكمية")} />
                    </td>
                    <td>
                      <input dir="ltr" type="number" min="0" step="0.01" value={l.price} onChange={(e) => patch(l.key, { price: e.target.value })} aria-label={t("سعر الوحدة")} />
                    </td>
                    <td className="num">{money(Number(l.price || p?.sale_price || 0) * Number(l.qty))}</td>
                    <td>
                      {lines.length > 1 && (
                        <button type="button" className="icon-btn" onClick={() => setLines((ls) => ls.filter((x) => x.key !== l.key))} aria-label={t("delete السطر")}>
                          ✕
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <button type="button" className="btn btn-sm" onClick={() => setLines((ls) => [...ls, newLine()])}>
            {t("+ إضافة سطر")}
          </button>
        </div>

        <section className="card card-pad pos-summary-card purchase-order-summary">
          <div className="purchase-cost-breakdown">
            <div className="pos-summary-total pos-summary-net"><span className="label">{t("إجمالي المرتجع")}</span><strong>{money(total)}</strong></div>
            <Field label={t("المبلغ المردود نقداً للعميل")} hint={party ? `${t("الباقي (")}${money(Math.max(total - refundNum, 0))}${t(") يُخصم من رصيد العميل")}` : t("بدون عميل: هذا رد نقدي فقط")}>
              <input dir="ltr" type="number" min="0" max={total || undefined} step="0.01" value={refund} placeholder="0" onChange={(e) => setRefund(e.target.value)} aria-label={t("المبلغ المردود نقداً للعميل")} />
            </Field>
            <Field label={t("طريقة الرد")}>
              <select value={method} onChange={(e) => setMethod(e.target.value as ReturnMethod)}>
                {Object.keys(RETURN_METHODS).map((m) => <option key={m} value={m}>{RETURN_METHODS[m as ReturnMethod][lang]}</option>)}
              </select>
            </Field>
          </div>
          <Field label={t("ملاحظات / سبب الإرجاع")}>
            <textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
          <p className="muted" style={{ fontSize: 13, textAlign: "center", margin: "4px 0 0" }}>
            {t("المرتجع نهائي ولا يمكن تعديله أو إلغاؤه بعد الحفظ؛ يتم إضافة الكميات للمخزون فوراً.")}
          </p>
          <div className="pos-summary-actions">
            <button type="submit" className="btn btn-primary pos-summary-primary" disabled={busy || !valid}>
              {busy ? t("جارٍ الحفظ…") : t("حفظ مرتجع المبيعات")}
            </button>
            <button type="button" className="btn" onClick={onClose}>{t("إلغاء")}</button>
          </div>
        </section>
      </form>
    </Modal>
  );
}

/** مرتجع مشتريات مستقل (بدون أمر شراء) — بنفس شكل «فاتورة شراء جديدة». */
function PurchaseReturnEditor({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const idempotencyKey = useRef<{ fingerprint: string; key: string } | null>(null);
  const { user } = useAuth();
  const { t, lang } = useI18n();
  const warehouses = useFetch(() => api.get<Warehouse[]>("/warehouses?limit=500"), "purchase-return-whs");
  interface Line { key: number; product: Product | null; qty: string; price: string; }
  let lineKey = 100;
  const newLine = (): Line => ({ key: ++lineKey, product: null, qty: "1", price: "" });
  const [lines, setLines] = useState<Line[]>([{ key: 1, product: null, qty: "1", price: "" }]);
  const [party, setParty] = useState<Party | null>(null);
  const [warehouse, setWarehouse] = useState("");
  const [refund, setRefund] = useState("");
  const [method, setMethod] = useState<ReturnMethod>("cash");
  const [notes, setNotes] = useState("");
  const { busy, error, run } = useAction();

  const patch = (key: number, change: Partial<Line>) => setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...change } : l)));
  const pickProduct = (key: number, p: Product | null) => patch(key, { product: p, price: p ? String(Number(p.cost_price)) : "" });
  const pickedLines = lines.filter((l) => l.product && Number(l.qty) > 0);
  const total = pickedLines.reduce((s, l) => s + Number(l.price || l.product?.cost_price || 0) * Number(l.qty), 0);
  const refundNum = refund === "" ? 0 : Number(refund);
  const valid = !!warehouse && pickedLines.length > 0 && pickedLines.every((l) => Number.isInteger(Number(l.qty)) && Number(l.qty) > 0 && Number(l.price || l.product?.cost_price || 0) >= 0) && refundNum >= 0 && refundNum <= total + 1e-9;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!valid) return;
    const body = {
      order_id: null,
      supplier_id: party?.id ?? null,
      warehouse_id: Number(warehouse),
      items: pickedLines.map((l) => ({ product_id: l.product!.id, quantity: Number(l.qty), unit_price: l.price === "" ? null : Number(l.price) })),
      refund_amount: String(refundNum),
      method,
      notes: notes.trim() || null,
    };
    const requestKey = getReturnRequestKey(idempotencyKey, body);
    void run(async () => {
      await api.post("/purchase-returns", body, { headers: { "Idempotency-Key": requestKey } });
      onDone();
    });
  };

  return (
    <Modal title={t("مرتجع مشتريات — بدون أمر شراء")} onClose={onClose} fullscreen>
      <form onSubmit={submit} className="purchase-order-editor">
        <Alert>{error}</Alert>
        <section className="quotation-editor" aria-label={t("بيانات مرتجع المشتريات")}>
          <header className="quotation-editor-head">
            <h2>{t("فاتورة مرتجع مشتريات")}</h2>
            <div>{t("رقم المرتجع: ")}<strong>{t("يُولَّد عند الحفظ")}</strong></div>
            <div>{t("التاريخ: ")}<strong>{dateTime(new Date().toISOString())}</strong></div>
          </header>
          <div className="quotation-editor-meta pos-document-meta">
            <div className="quotation-meta-column">
              <Field label={t("اسم المورد")} hint={t("اختياري — بدون مورد لن يؤثر رصيد أي مورد")}>
                <Lookup<Party> path="/suppliers" params={{ is_active: true }} value={party} onChange={setParty} label={(x) => x.name} placeholder={t("ابحث عن مورد…")} autoFocus />
              </Field>
              <Field label={t("اسم المخزن")} hint={t("تُخصم الكميات من المخزن المختار")}>
                <select value={warehouse} onChange={(e) => setWarehouse(e.target.value)} required aria-label={t("اسم المخزن")}>
                  <option value="">{t("— اختر المخزن —")}</option>
                  {(warehouses.data ?? []).filter((w) => w.is_active).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
                </select>
              </Field>
            </div>
            <div className="quotation-meta-column">
              <Field label={t("مسؤول المشتريات")}>
                <input value={user?.full_name || user?.username || ""} readOnly aria-label={t("مسؤول المشتريات")} />
              </Field>
              <Field label={t("نوع المرتجع")}>
                <input value={t("مرتجع مورد — بدون فاتورة شراء")} readOnly aria-label={t("نوع المرتجع")} />
              </Field>
            </div>
          </div>
        </section>

        <div className="card card-pad pos-items-card purchase-order-items">
          <table className="lines">
            <thead>
              <tr>
                <th>{t("المنتج")}</th>
                <th style={{ width: 90 }}>{t("الكمية")}</th>
                <th style={{ width: 130 }}>{t("تكلفة الوحدة")}</th>
                <th className="num" style={{ width: 130 }}>{t("الإجمالي")}</th>
                <th style={{ width: 36 }} />
              </tr>
            </thead>
            <tbody>
              {lines.map((l) => {
                const p = l.product;
                return (
                  <tr key={l.key}>
                    <td>
                      <Lookup<Product>
                        path="/products"
                        params={{ is_active: true }}
                        value={l.product}
                        onChange={(x) => pickProduct(l.key, x)}
                        label={(x) => `${x.name} (${x.sku}) — ${t("المتاح ")}${x.quantity}`}
                        text={(x) => `${x.name} (${x.sku})`}
                        placeholder={t("ابحث بالاسم أو الكود…")}
                      />
                    </td>
                    <td>
                      <input type="number" min="1" step="1" value={l.qty} onChange={(e) => patch(l.key, { qty: e.target.value })} aria-label={t("الكمية")} />
                    </td>
                    <td>
                      <input dir="ltr" type="number" min="0" step="0.01" value={l.price} onChange={(e) => patch(l.key, { price: e.target.value })} aria-label={t("تكلفة الوحدة")} />
                    </td>
                    <td className="num">{money(Number(l.price || p?.cost_price || 0) * Number(l.qty))}</td>
                    <td>
                      {lines.length > 1 && (
                        <button type="button" className="icon-btn" onClick={() => setLines((ls) => ls.filter((x) => x.key !== l.key))} aria-label={t("delete السطر")}>
                          ✕
                        </button>
                      )}
                      {p && Number(l.qty) > p.quantity && (
                        <span className="low" title={t("الكمية أكبر من المتاح حالياً")} style={{ marginInlineStart: 4 }}>
                          ⚠
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <button type="button" className="btn btn-sm" onClick={() => setLines((ls) => [...ls, newLine()])}>
            {t("+ إضافة سطر")}
          </button>
        </div>

        <section className="card card-pad pos-summary-card purchase-order-summary">
          <div className="purchase-cost-breakdown">
            <div className="pos-summary-total pos-summary-net"><span className="label">{t("إجمالي المرتجع")}</span><strong>{money(total)}</strong></div>
            <Field label={t("المبلغ المستلم نقداً من المورد")} hint={`${t("الباقي (")}${money(Math.max(total - refundNum, 0))}${t(") يُخصم من رصيد المورد")}`}>
              <input dir="ltr" type="number" min="0" max={total || undefined} step="0.01" value={refund} placeholder="0" onChange={(e) => setRefund(e.target.value)} aria-label={t("المبلغ المستلم نقداً من المورد")} />
            </Field>
            <Field label={t("طريقة الرد")}>
              <select value={method} onChange={(e) => setMethod(e.target.value as ReturnMethod)}>
                {Object.keys(RETURN_METHODS).map((m) => <option key={m} value={m}>{RETURN_METHODS[m as ReturnMethod][lang]}</option>)}
              </select>
            </Field>
          </div>
          <Field label={t("ملاحظات / سبب الإرجاع")}>
            <textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
          <p className="muted" style={{ fontSize: 13, textAlign: "center", margin: "4px 0 0" }}>
            {t("المرتجع نهائي ولا يمكن تعديله أو إلغاؤه بعد الحفظ؛ يتم خصم الكميات من المخزون فوراً.")}
          </p>
          <div className="pos-summary-actions">
            <button type="submit" className="btn btn-primary pos-summary-primary" disabled={busy || !valid}>
              {busy ? t("جارٍ الحفظ…") : t("حفظ مرتجع المشتريات")}
            </button>
            <button type="button" className="btn" onClick={onClose}>{t("إلغاء")}</button>
          </div>
        </section>
      </form>
    </Modal>
  );
}
