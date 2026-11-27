/** نقطة المشتريات ومسودة المبيعات — غلاف الشاشة: القائمة والطباعة والفلاتر (بعد تقسيم الملف الأصلي). */
import { useState } from "react";
import { api } from "../../api";
import { toast } from "../../toast";
import { useI18n } from "../../i18n";
import { dateTime, money } from "../../format";
import { useFetch, usePagedList } from "../../hooks";
import type { EtaSubmission, Order, Warehouse } from "../../types";
import { sendInvoiceWhatsApp } from "./shared";
import { Alert, Empty, Loading, PageHeader, Pager, PaymentBadge, StatusBadge } from "../../ui";
import { OrderDetail } from "./OrderDetail";
import { OrderForm } from "./OrderForm";
import type { Kind, KindConfig } from "./shared";

/** تهريب HTML لقيم المستخدم قبل حقنها في نافذة الطباعة */
const esc = (s: unknown) => String(s ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch] || ch));
const ORDER_STATUS_TEXT: Record<string, string> = { draft: "مسودة", received: "تم الاستلام", confirmed: "مؤكد", cancelled: "ملغي", partial: "استلام جزئي" };
const PAYMENT_TEXT: Record<string, string> = { paid: "مدفوع", partial: "جزئي", unpaid: "غير مدفوع" };

export const PurchaseOrders = () => <OrdersScreen kind="purchase" />;
export const SalesOrders = () => <OrdersScreen kind="sales" />;

function partyId(o: Order, cfg: KindConfig): number | undefined {
  return o[cfg.partyField];
}

/** Warehouses are few, so the full list is loaded once and names are looked up locally. */
function warehouseName(list: Warehouse[] | null, id: number): string {
  return list?.find((w) => w.id === id)?.name ?? `#${id}`;
}

function OrdersScreen({ kind }: { kind: Kind }) {
  const { t } = useI18n();
  const cfg: KindConfig = kind === "purchase"
    ? {
      title: t("نقطة مشتريات"),
      orderWord: t("الفاتورة"),
      path: "/purchase-orders",
      partyPath: "/suppliers",
      partyField: "supplier_id",
      partyLabel: t("المورد"),
      priceField: "unit_cost",
      priceLabel: t("تكلفة الوحدة"),
      newLabel: t("+ فاتورة شراء جديدة"),
      commit: { path: "receive", label: t("استلام البضاعة"), confirmText: t("تأكيد استلام البضاعة؟ ستزيد كميات المخزون ويُحدَّث سعر التكلفة.") },
      doneStatus: "received",
      docPrefix: "purchase-order",
      returnPath: "/purchase-returns",
      returnWord: t("مرتجع للمورد"),
      refundLabel: t("المبلغ المستلم نقداً من المورد الآن"),
    }
    : {
      title: t("مسودة المبيعات"),
      orderWord: t("المسودة"),
      path: "/sales-orders",
      partyPath: "/customers",
      partyField: "customer_id",
      partyLabel: t("العميل"),
      priceField: "unit_price",
      priceLabel: t("سعر الوحدة"),
      newLabel: t("+ مسودة مبيعات جديدة"),
      commit: { path: "confirm", label: t("تحويل إلى فاتورة مبيعات"), confirmText: t("تحويل المسودة إلى فاتورة مبيعات؟ ستُخصم الكميات من الأرصدة وتصبح فاتورة مبيعات مؤكدة.") },
      doneStatus: "confirmed",
      docPrefix: "invoice",
      returnPath: "/sales-returns",
      returnWord: t("مرتجع من العميل"),
      refundLabel: t("المبلغ المردود نقداً للعميل الآن"),
    };
  const [status] = useState(kind === "sales" ? "draft" : "");
  const [search, setSearch] = useState("");
  const [creating, setCreating] = useState(false);
  const [editOrder, setEditOrder] = useState<Order | null>(null);
  const [viewId, setViewId] = useState<number | null>(null);
  const [freshView, setFreshView] = useState<Order | null>(null);

  const orders = usePagedList<Order>(cfg.path, { status_filter: status, search: search.trim() });
  const rows = orders.data ?? [];

  // حالة الفاتورة الإلكترونية لكل أمر مبيعات مؤكد
  const etaSubs = useFetch(
    () => (kind === "sales" ? api.get<EtaSubmission[]>("/eta/submissions?limit=200") : Promise.resolve([])),
    `eta-subs-${kind}`,
  );
  const etaStatus: Record<number, EtaSubmission | undefined> = {};
  for (const st of etaSubs.data ?? []) etaStatus[st.order_id] = st;
  const [etaSubmitting, setEtaSubmitting] = useState<number | null>(null);
  const submitEta = async (orderId: number) => {
    if (!confirm("إرسال الفاتورة إلى منظومة الضرائب الإلكترونية؟")) return;
    setEtaSubmitting(orderId);
    try {
      const r: any = await api.post(`/eta/submit/${orderId}`, {});
      toast(r?.status === "valid" ? "قُبلت الفاتورة في المنظومة ✓" : `حالة الإرسال: ${r?.status}`);
      etaSubs.reload();
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setEtaSubmitting(null); }
  };
  const warehouses = useFetch(() => api.get<Warehouse[]>("/warehouses?limit=500"), "wh");

  const view = viewId != null
    ? (freshView?.id === viewId ? freshView : orders.data?.find((o) => o.id === viewId) ?? null)
    : null;

  return (
    <>
      <PageHeader title={kind === "purchase" ? t("orders.purchaseTitle") : t("orders.salesTitle")}>
        {rows.length > 0 && (
          <button className="btn-print pill-lg" onClick={() => {
            const f = document.createElement("iframe"); f.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;"; document.body.appendChild(f); const w = f.contentWindow;
            if (!w) return;
            const listTitle = kind === "purchase" ? t("بيان أوامر الشراء") : t("بيان مسودة المبيعات");
            const rowsHtml = rows.map((o) => `
              <tr>
                <td>${esc(`#${o.id}`)}</td>
                <td>${esc(dateTime(o.created_at))}</td>
                <td>${esc(o.party_name ?? "—")}</td>
                <td>${esc(warehouseName(warehouses.data, o.warehouse_id))}</td>
                <td>${esc(ORDER_STATUS_TEXT[o.status] || o.status)}</td>
                <td>${esc(money(o.total_amount))}</td>
                <td>${o.payment_status ? esc(PAYMENT_TEXT[o.payment_status] || o.payment_status) : "—"}</td>
              </tr>`).join("");
            const totalSum = rows.reduce((s, o) => s + Number(o.total_amount), 0);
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
              <p class="muted">${esc(t("عدد المستندات: "))}${rows.length} · ${esc(dateTime(new Date().toISOString()))}</p>
              <table>
                <thead><tr><th>${t("رقم ")}${cfg.orderWord}</th><th>${t("التاريخ")}</th><th>${cfg.partyLabel}</th><th>${t("المخزن")}</th><th>${t("الحالة")}</th><th>${t("الإجمالي")}</th><th>${t("السداد")}</th></tr></thead>
                <tbody>${rowsHtml}</tbody>
              </table>
              <p class="total">${t("الإجمالي: ")}${money(totalSum)}</p>
              </body></html>`);
            w.document.close(); w.focus(); setTimeout(() => { try { w.print(); } catch { /* ignore */ } }, 400); w.addEventListener("afterprint", () => setTimeout(() => f.remove(), 500)); setTimeout(() => f.remove(), 120000);
          }}>
            {t("طباعة")}
          </button>
        )}
        <button className="btn btn-primary btn-page-primary" onClick={() => setCreating(true)}>
          {kind === "purchase" ? t("orders.newPurchase") : t("orders.newSale")}
        </button>
      </PageHeader>

      <div className="orders-toolbar transaction-search-toolbar">
        <label className="orders-search transaction-search">
          <span aria-hidden="true">⌕</span>
          <input
            type="search"
            placeholder={kind === "sales" ? t("ابحث في فواتير البيع والعميل…") : t("ابحث في أوامر الشراء والمورد…")}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
        <span className="orders-toolbar-count">
          {t("الإجمالي")}
          <b>{orders.total}</b>
        </span>
      </div>

      <Alert>{orders.error || warehouses.error}</Alert>

      <div className={`card table-wrap orders-table-card ${kind === "sales" ? "sales-orders-table" : "purchase-orders-table"}`}>
        {orders.loading && !orders.data ? (
          <Loading />
        ) : orders.data && orders.data.length > 0 ? (
          <table className="orders-table">
            <thead>
              <tr>
                <th>{t("رقم ")}{cfg.orderWord}</th>
                <th>{t("التاريخ")}</th>
                <th>{cfg.partyLabel}</th>
                <th>{t("المخزن")}</th>
                <th>{t("الحالة")}</th>
                <th className="num">{t("الإجمالي")}</th>
                <th>{t("السداد")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {orders.data.map((o) => (
                <tr key={o.id}>
                  <td>#{o.id}</td>
                  <td>{dateTime(o.created_at)}</td>
                  <td>{o.party_name ?? `#${partyId(o, cfg)}`}</td>
                  <td>{warehouseName(warehouses.data, o.warehouse_id)}</td>
                  <td>
                    <StatusBadge status={o.status} />
                    {kind === "sales" && o.status === "confirmed" && (o.notes || "").includes("مُسلَّمة كاملة") && (
                      <span style={{ display: "block", fontSize: 11, color: "#15803d", fontWeight: 700 }}>مُسلَّمة كاملة ✓</span>
                    )}
                  </td>
                  <td className="num">{money(o.total_amount)}</td>
                  <td>
                    <PaymentBadge status={o.payment_status} />
                  </td>
                  <td className="actions orders-row-actions">
                    <button className="btn-view" onClick={() => { setFreshView(null); setViewId(o.id); }}>
                      {t("عرض")}
                    </button>
                    {kind === "purchase" && (
                      <>
                        <button className="btn-edit" disabled={o.status !== "draft" && o.status !== "received"}
                          title={o.status === "received" ? t("تعديل الأمر المستلم — يُعكس الاستلام القديم ويُعاد بالبيانات الجديدة")
                            : o.status === "draft" ? t("تعديل بيانات المسودة")
                            : o.status === "partial" ? t("أكمل الاستلام أولًا ثم عدّل الأمر")
                            : t("الأمر ملغي — لا يمكن تعديله — أنشئ أمرًا جديدًا")}
                          onClick={() => setEditOrder(o)}>
                          {t("تعديل")}
                        </button>
                        <button className="btn-delete"
                          title={o.status === "draft" || o.status === "cancelled" ? t("حذف نهائيًا — لا يمكن التراجع")
                            : t("حذف مع عكس الاستلام — يُخصم المخزون المُستلم ويُعكس القيد المحاسبي")}
                          onClick={async () => {
                            const rev = o.status === "received" || o.status === "partial";
                            if (!confirm(`${t("حذف")} #${o.id}؟ ${rev ? t("سيُخصم المخزون المُستلم ويُعكس القيد المحاسبي — ") : ""}${t("لا يمكن التراجع.")}`)) return;
                            try {
                              await api.del(`${cfg.path}/${o.id}`);
                              if (viewId === o.id) setViewId(null);
                              orders.reload();
                            } catch (e) { toast((e as Error).message, "error"); }
                          }}>
                          {t("حذف")}
                        </button>
                      </>
                    )}
                    {kind === "sales" && o.status === "confirmed" && !(o.notes || "").includes("مُسلَّمة كاملة") && (
                      <button className="order-action-delivery" onClick={async () => {
                        const input = prompt("كمية التسليم لهذا الأمر (تسليم جزئي) — لكل صنف واحد:", "1");
                        if (input === null) return;
                        const qty = Number(input);
                        if (!qty || qty <= 0) return;
                        try {
                          const detail: any = await api.get(`/sales-orders/${o.id}`);
                          const item = detail.items?.[0];
                          if (!item) return;
                          await api.post(`/sales-orders/${o.id}/deliveries`, {
                            items: [{ product_id: item.product_id, quantity: qty }],
                          });
                          orders.reload();
                        } catch (e) { toast((e as Error).message, "error"); }
                      }}>🚚 تسليم</button>
                    )}
                    {kind === "sales" && o.status === "confirmed" && (
                      <button className="order-action-whatsapp" title={t("إرسال الفاتورة للعميل على واتساب")}
                        onClick={() => void sendInvoiceWhatsApp(cfg, o.id, o.party_name ?? undefined)}>
                        💬 واتساب
                      </button>
                    )}
                    {kind === "sales" && o.status === "confirmed" && (() => {
                      const st = etaStatus[o.id];
                      return (
                        <>
                          {st ? (
                            <span title={st.errors ? JSON.stringify(st.errors) : ""} style={{
                              padding: "2px 8px", borderRadius: 999, fontSize: 11, fontWeight: 700,
                              background: st.status === "valid" ? "rgba(21,128,61,.12)" : st.status === "invalid" ? "rgba(185,28,28,.12)" : "rgba(245,158,11,.15)",
                              color: st.status === "valid" ? "#15803d" : st.status === "invalid" ? "#b91c1c" : "#b45309",
                            }}>
                              {st.status === "valid" ? "🧾 منظومة ✓" : st.status === "invalid" ? "منظومة ✖" : "منظومة…"}
                            </span>
                          ) : (
                            <button className="order-action-eta" disabled={etaSubmitting === o.id}
                              title="إرسال الفاتورة إلى منظومة الضرائب"
                              onClick={() => void submitEta(o.id)}>
                              {etaSubmitting === o.id ? "…" : "🧾 منظومة"}
                            </button>
                          )}
                        </>
                      );
                    })()}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{search.trim() ? t("لا نتائج مطابقة") : t("orders.empty")}</Empty>
        )}
        <Pager list={orders} />
      </div>

      {creating && (
        <OrderForm
          cfg={cfg}
          warehouses={(warehouses.data ?? []).filter((w) => w.is_active && !w.is_transit)}
          onClose={() => setCreating(false)}
          onSaved={(id) => {
            setCreating(false);
            orders.setPage(1);
            orders.reload();
            setViewId(id);
          }}
        />
      )}
      {editOrder && (
        <OrderForm
          cfg={cfg}
          edit={editOrder}
          warehouses={(warehouses.data ?? []).filter((w) => w.is_active && !w.is_transit)}
          onClose={() => setEditOrder(null)}
          onSaved={(id, saved) => {
            setEditOrder(null);
            orders.reload();
            // اعرض النسخة التي أرجعها الخادم مباشرةً؛ لا تعتمد على بيانات القائمة القديمة.
            if (kind === "purchase") {
              toast(`${t("تم تحديث أمر الشراء")} PO-${id} ${t("بنفس الرقم")}`);
              setFreshView(saved ?? null);
              setViewId(id);
            }
          }}
        />
      )}
      {view && (
        <OrderDetail
          cfg={cfg}
          order={view}
          partyName={view.party_name ?? `#${partyId(view, cfg)}`}
          warehouseName={warehouseName(warehouses.data, view.warehouse_id)}
          onClose={() => { setViewId(null); setFreshView(null); }}
          onChanged={async () => {
            orders.reload();
            if (kind === "purchase") {
              try { setFreshView(await api.get<Order>(`/purchase-orders/${view.id}`)); }
              catch { setFreshView(null); }
            }
          }}
        />
      )}
    </>
  );
}
