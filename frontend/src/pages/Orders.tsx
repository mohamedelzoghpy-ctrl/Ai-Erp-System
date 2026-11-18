import { useEffect, useState, type FormEvent } from "react";
import { toast } from "../toast";
import { api } from "../api";
import { useAuth } from "../auth";
import { useI18n } from "../i18n";
import { ReturnDialog } from "./Returns";
import { dateTime, money, num } from "../format";
import { useAction, useFetch, usePagedList } from "../hooks";
import type { EtaSubmission, Order, OrderStatus, Party, Product, SalesRep, Warehouse } from "../types";
import { Alert, Empty, Field, Loading, Lookup, Modal, PageHeader, Pager, PaymentBadge, StatusBadge } from "../ui";

type Kind = "purchase" | "sales";

/** تهريب HTML لقيم المستخدم قبل حقنها في نافذة الطباعة */
const esc = (s: unknown) => String(s ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch] || ch));
const ORDER_STATUS_TEXT: Record<string, string> = { draft: "مسودة", received: "تم الاستلام", confirmed: "مؤكد", cancelled: "ملغي", partial: "استلام جزئي" };
const PAYMENT_TEXT: Record<string, string> = { paid: "مدفوع", partial: "جزئي", unpaid: "غير مدفوع" };

interface KindConfig {
  title: string;
  /** singular word for one document, used across headings and confirmations */
  orderWord: string;
  path: string;
  partyPath: string;
  partyField: "supplier_id" | "customer_id";
  partyLabel: string;
  priceField: "unit_cost" | "unit_price";
  priceLabel: string;
  newLabel: string;
  /** the transition that moves stock */
  commit: { path: string; label: string; confirmText: string };
  /** status after commit */
  doneStatus: OrderStatus;
  /** fallback file name prefix for downloads */
  docPrefix: string;
  returnPath: string;
  returnWord: string;
  refundLabel: string;
}

export const PurchaseOrders = () => <OrdersScreen kind="purchase" />;
export const SalesOrders = () => <OrdersScreen kind="sales" />;

// ==== إرسال الفاتورة للعميل على واتساب (wa.me deep-link — بدون أي API مدفوع) ====
function normalizeWaPhone(phone: string | null | undefined): string | null {
  if (!phone) return null;
  let digits = phone.replace(/[^\d]/g, "");
  if (digits.startsWith("0020")) digits = digits.slice(2);
  else if (digits.startsWith("+20")) digits = "20" + digits.slice(3);
  else if (digits.startsWith("0")) digits = "20" + digits.slice(1);
  return digits.length >= 10 ? digits : null;
}

function invoiceWhatsAppText(order: any, partyName: string, orderWord: string): string {
  const cur = "ج.م";
  const lines = (order.items ?? [])
    .map((it: any) => `• ${it.product_name ?? ""} × ${num(it.quantity)} = ${money(Number(it.quantity) * Number(it.unit_price))} ${cur}`)
    .join("\n");
  const paid = Number(order.paid_amount ?? 0);
  const balance = Number(order.balance_due ?? 0);
  return [
    `🧾 ${orderWord} #${order.id}`,
    `📅 ${dateTime(order.created_at)}`,
    `👤 ${partyName}`,
    "━━━━━━━━━━━━━━",
    lines,
    "━━━━━━━━━━━━━━",
    `💰 الإجمالي: ${money(order.total_amount)} ${cur}`,
    paid > 0 ? `✅ المدفوع: ${money(paid)} ${cur}` : "",
    balance > 0 ? `⏳ المتبقي: ${money(balance)} ${cur}` : "",
    "",
    "شكرًا لتعاملكم معنا 🌟",
  ].filter(Boolean).join("\n");
}

async function sendInvoiceWhatsApp(cfg: KindConfig, orderId: number, partyName?: string) {
  // التاب يُفتح فورًا داخل الحدث (قبل أي await) حتى لا يمنعه حاجب النوافذ المنبثقة، ثم يُوجَّه لواتساب
  const w = window.open("", "_blank");
  try {
    const order: any = await api.get(`${cfg.path}/${orderId}`);
    let phone: string | null = null;
    if (order.customer_id) {
      const c = await api.get<{ phone: string | null }>(`/${cfg.partyPath}/${order.customer_id}`);
      phone = normalizeWaPhone(c?.phone);
    }
    if (!w) {
      toast("تم منع فتح نافذة واتساب — اسمح بالنوافذ المنبثقة لهذا الموقع");
      return;
    }
    if (!phone) {
      w.close();
      toast("لا يوجد رقم هاتف صالح للعميل — أضف الرقم في ملف العميل (بصيغة 01xxxxxxxxx)");
      return;
    }
    const msg = invoiceWhatsAppText(order, partyName ?? order.party_name ?? "", cfg.orderWord);
    w.location.href = `https://wa.me/${phone}?text=${encodeURIComponent(msg)}`;
  } catch (e) {
    try { w?.close(); } catch { /* ignore */ }
    toast((e as Error).message, "error");
  }
}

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

  const view = viewId != null ? orders.data?.find((o) => o.id === viewId) ?? null : null;

  return (
    <>
      <PageHeader title={kind === "purchase" ? t("orders.purchaseTitle") : t("orders.salesTitle")}>
        <input placeholder={t("بحث…")} value={search} onChange={(e) => setSearch(e.target.value)} style={{ width: 200 }} />
        {rows.length > 0 && (
          <button className="btn btn-primary" onClick={() => {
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
            🖨 {t("طباعة")}
          </button>
        )}
        <button className="btn btn-primary btn-page-primary" onClick={() => setCreating(true)}>
          {kind === "purchase" ? t("orders.newPurchase") : t("orders.newSale")}
        </button>
      </PageHeader>

      <Alert>{orders.error || warehouses.error}</Alert>

      <div className="card table-wrap">
        {orders.loading && !orders.data ? (
          <Loading />
        ) : orders.data && orders.data.length > 0 ? (
          <table>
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
                  <td className="actions">
                    <button className="btn-view" onClick={() => setViewId(o.id)}>
                      {t("عرض")}
                    </button>
                    {kind === "purchase" && (
                      <>
                        <button className="btn-edit" disabled={o.status !== "draft" && o.status !== "received"}
                          title={o.status === "received" ? t("تعديل الأمر المستلم — يُعكس الاستلام القديم ويُعاد بالبيانات الجديدة")
                            : o.status === "draft" ? t("تعديل بيانات المسودة")
                            : o.status === "partial" ? t("أكمل الاستلام أولًا ثم عدّل الأمر")
                            : t("الأمر ملغاة — أنشئ أمرًا جديدًا")}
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
                      <button className="btn btn-sm" onClick={async () => {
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
                      <button className="btn btn-sm" title={t("إرسال الفاتورة للعميل على واتساب")}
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
                            <button className="btn btn-sm" disabled={etaSubmitting === o.id}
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
          onSaved={() => {
            setEditOrder(null);
            orders.reload();
          }}
        />
      )}
      {view && (
        <OrderDetail
          cfg={cfg}
          order={view}
          partyName={view.party_name ?? `#${partyId(view, cfg)}`}
          warehouseName={warehouseName(warehouses.data, view.warehouse_id)}
          onClose={() => setViewId(null)}
          onChanged={() => {
            orders.reload();
          }}
        />
      )}
    </>
  );
}

// ---------------------------------------------------------------- new order
interface Line {
  key: number;
  product: Product | null;
  quantity: string;
  price: string;
}

let lineKey = 1;
const newLine = (): Line => ({ key: lineKey++, product: null, quantity: "1", price: "" });

function OrderForm({
  cfg,
  warehouses,
  edit,
  onClose,
  onSaved,
}: {
  cfg: KindConfig;
  warehouses: Warehouse[];
  /** عند التعديل: أمر شراء مسودة — يُحمَّل في الفورم ويُحفظ عبر PUT (بدون حركة مخزون) */
  edit?: Order | null;
  onClose: () => void;
  onSaved: (id: number) => void;
}) {
  const { user } = useAuth();
  const { t } = useI18n();
  const safes = useFetch(() => api.get<{ id: number; name: string; is_active: boolean; branch_id: number }[]>("/safes"), "purchase-order-safes");
  const currencies = useFetch(() => api.get<{ id: number; code: string; name: string; rate: string; is_active: boolean }[]>("/currencies"), "order-form-currencies");
  // استخراج الخصم الأصلي من ملاحظات الأمر المُنشأة عند الحفظ: "الخصم: X (Y%)" أو "الخصم: X"
  const editDiscount = (() => {
    const m = (edit?.notes ?? "").match(/الخصم: [\d.]+ \(([\d.]+)%\)/);
    if (m) return { mode: "percent" as const, value: m[1] };
    const amt = edit ? Number(edit.discount_amount ?? 0) : 0;
    return { mode: "amount" as const, value: amt > 0 ? String(amt) : "" };
  })();
  const [party, setParty] = useState<Party | null>(edit ? ({ id: edit[cfg.partyField] ?? 0, name: edit.party_name ?? "" } as Party) : null);
  const [warehouse, setWarehouse] = useState(edit ? String(edit.warehouse_id) : warehouses.length === 1 ? String(warehouses[0].id) : "");
  const [paymentMode, setPaymentMode] = useState<"cash" | "credit">("credit");
  const [safeId, setSafeId] = useState("");
  const [discountMode, setDiscountMode] = useState<"amount" | "percent">(editDiscount.mode);
  const [discountValue, setDiscountValue] = useState(editDiscount.value);
  const [taxEnabled, setTaxEnabled] = useState(edit ? Number(edit.tax_amount) > 0 : true);
  const [currencyId, setCurrencyId] = useState(edit ? String(edit.currency_id ?? "") : "");
  const [fxRate, setFxRate] = useState(edit ? String(edit.exchange_rate ?? "") : "");
  const selectedCurrency = (currencies.data ?? []).find((x) => String(x.id) === currencyId);
  // ملاحظات المستخدم فقط — بدون ما تُنسخ معها الخصم/الضريبة المُولَّدة تلقائيًا في الملاحظات
  const [notes, setNotes] = useState(() =>
    (edit?.notes ?? "").split(" · ").filter((x) => !x.startsWith("الخصم:") && !x.startsWith("ضريبة القيمة المضافة")).join(" · ").trim(),
  );
  const reps = useFetch(() => api.get<SalesRep[]>("/reps?active_only=true"), "sales-order-reps");
  const [repId, setRepId] = useState("");
  const [lines, setLines] = useState<Line[]>(edit ? [] : [newLine()]);
  const { busy, error, run } = useAction();

  // عند التعديل: تحميل بيانات الأصناف الكاملة للبنود المحفوظة (السعر يُحفظ كما هو — مش سعر التكلفة الافتراضي)
  useEffect(() => {
    if (!edit) return;
    let alive = true;
    Promise.all(edit.items.map(async (it) => {
      let product: Product | null = null;
      try { product = await api.get<Product>(`/products/${it.product_id}`); } catch { /* صنف محذوف — يُترك فارغًا للاختيار اليدوي */ }
      return { key: lineKey++, product, quantity: String(it.quantity), price: String(it[cfg.priceField] ?? "0") };
    })).then((ls) => { if (alive) setLines(ls); });
    return () => { alive = false; };
  }, [edit, cfg.priceField]);

  const isPurchaseOrder = cfg.priceField === "unit_cost";
  const [docType, setDocType] = useState<"order" | "quotation">("order");
  // استلام لاحق: تحفظ فاتورة الشراء مسودة تُستلم لاحقًا كليًا أو جزئيًا
  const [laterReceive, setLaterReceive] = useState(false);

  // Picking a warehouse resets the safe; the effect below auto-fills it from the
  // safe(s) of the branch the selected warehouse belongs to.
  const pickWarehouse = (id: string) => {
    setWarehouse(id);
    setSafeId("");
  };

  useEffect(() => {
    if (warehouse === "" || !safes.data) return;
    const branchId = warehouses.find((w) => String(w.id) === warehouse)?.branch_id;
    if (branchId === undefined) return;
    const branchSafe = safes.data.find((s) => s.is_active && s.branch_id === branchId);
    setSafeId((current) => (current === "" && branchSafe ? String(branchSafe.id) : current));
  }, [warehouse, safes.data, warehouses]);
  const defaultPrice = (p: Product | undefined) => (p ? (cfg.priceField === "unit_cost" ? p.cost_price : p.sale_price) : "");

  const patch = (key: number, change: Partial<Line>) => setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...change } : l)));
  const pickProduct = (key: number, p: Product | null) => patch(key, { product: p, price: p ? String(Number(defaultPrice(p))) : "" });

  const lineTotal = (l: Line) => (Number(l.quantity) || 0) * (Number(l.price) || 0);
  const total = lines.reduce((s, l) => s + lineTotal(l), 0);
  const filled = lines.filter((l) => l.product);
  const discountAmount = discountMode === "percent" ? total * (Number(discountValue) || 0) / 100 : Number(discountValue) || 0;
  const taxableAmount = Math.max(0, total - discountAmount);
  const vatAmount = taxEnabled ? Math.round(taxableAmount * 0.14 * 100) / 100 : 0;
  const netInvoice = taxableAmount + vatAmount;
  const validDiscount = Number.isFinite(Number(discountValue || 0)) && Number(discountValue || 0) >= 0 && (discountMode === "percent" ? Number(discountValue || 0) <= 100 : discountAmount <= total);
  const valid = !!party && !!warehouse && filled.length > 0 && validDiscount && (!isPurchaseOrder || paymentMode === "credit" || !!safeId) && filled.every((l) => Number.isInteger(Number(l.quantity)) && Number(l.quantity) > 0 && Number(l.price) >= 0);

  const pickCurrency = (id: string) => {
    setCurrencyId(id);
    const cur = (currencies.data ?? []).find((x) => String(x.id) === id);
    setFxRate(cur ? String(cur.rate) : "");
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!valid) return;
    void run(async () => {
      const base = {
        [cfg.partyField]: party!.id,
        warehouse_id: Number(warehouse),
        notes: notes.trim() || null,
        discount_mode: discountMode,
        discount_value: discountValue || "0",
        tax_rate: taxEnabled ? "14" : "0",
        ...(currencyId ? { currency_id: Number(currencyId) } : {}),
        items: filled.map((l) => ({ product_id: l.product!.id, quantity: Number(l.quantity), [cfg.priceField]: l.price })),
      };
      const created = edit
        ? await api.put<Order>(`${cfg.path}/${edit.id}`, base)
        : await api.post<Order>(cfg.path, {
          ...base,
          ...(isPurchaseOrder ? { payment_mode: paymentMode, safe_id: paymentMode === "cash" ? Number(safeId) : null, auto_receive: !laterReceive } : { rep_id: repId === "" ? null : Number(repId), safe_id: safeId === "" ? null : Number(safeId), document_type: docType }),
        });
      onSaved(created.id);
      // فاتورة شراء جديدة: الطباعة تفتح مع الحفظ (فشلها لا يلغي الحفظ الناجح)
      if (!edit && isPurchaseOrder) {
        void api.printPdf(`${cfg.path}/${created.id}/pdf`)
          .catch((e) => toast(`${t("تم الحفظ بنجاح، لكن فشلت الطباعة: ")}${(e as Error).message}`));
      }
    });
  };

  return (
    <Modal title={edit ? `${t("تعديل")} ${cfg.orderWord} #${edit.id}` : cfg.newLabel.replace("+ ", "")} onClose={onClose} fullscreen>
      <form onSubmit={submit} className="purchase-order-editor">
        <Alert>{error || (isPurchaseOrder ? safes.error : null)}</Alert>
        <section className="quotation-editor" aria-label={t("بيانات الفاتورة")}>
          <header className="quotation-editor-head">
            <h2>{edit ? `${t("تعديل")} ${cfg.orderWord} #${edit.id}` : cfg.newLabel.replace("+ ", "")}</h2>
            <div>{cfg.partyField === "customer_id" ? t("رقم المسودة") : t("رقم الفاتورة")}: <strong>{edit ? `#${edit.id}` : t("يُولَّد عند الحفظ")}</strong></div>
            <div>{t("التاريخ: ")}<strong>{dateTime(edit ? edit.created_at : new Date().toISOString())}</strong></div>
          </header>
          <div className="quotation-editor-meta pos-document-meta">
            <div className="quotation-meta-column">
              <Field label={cfg.partyLabel}>
                <Lookup<Party> path={cfg.partyPath} params={{ is_active: true }} value={party} onChange={setParty} label={(p) => p.name} placeholder={`${t("ابحث عن ")}${cfg.partyLabel}…`} autoFocus />
                {!isPurchaseOrder && party && party.credit_limit != null && (() => {
                  const limit = Number(party.credit_limit);
                  const used = Number(party.balance ?? 0);
                  const remaining = Math.max(0, limit - used);
                  const usagePct = limit > 0 ? Math.round((used / limit) * 100) : 0;
                  const danger = usagePct >= 80;
                  return (
                    <span className="field-hint" style={danger ? { color: "#b91c1c", fontWeight: 700 } : undefined}>
                      {danger ? "⚠️ " : ""}{t("الحد الائتماني: ")}{money(party.credit_limit)} · {t("المستحق: ")}{money(party.balance ?? "0")} ({usagePct}%) · {t("المتبقي: ")}{money(remaining)}{danger ? ` — ${t("قارب على تجاوز الحد!")}` : ""}
                    </span>
                  );
                })()}
              </Field>
              <Field label={t("اسم المخزن")}>
                <select value={warehouse} onChange={(e) => pickWarehouse(e.target.value)} required>
                  <option value="">{t("— اختر المخزن —")}</option>
                  {warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
                </select>
              </Field>
            </div>
            <div className="quotation-meta-column">
              {isPurchaseOrder ? <>
                <Field label={t("مسؤول المشتريات")}>
                  <input value={user?.full_name || user?.username || ""} readOnly aria-label={t("مسؤول المشتريات")} />
                </Field>
                {edit ? (
                  <span className="field-hint">
                    {edit.status === "received"
                      ? t("الأمر مستلم — الحفظ يعكس الاستلام القديم ويعيد استلام البيانات الجديدة ويحسب متوسط التكلفة من جديد.")
                      : t("المسودة تُعدَّل بدون أي حركة مخزون — الدفع والاستلام يتمان من تفاصيل الفاتورة عند وصول البضاعة.")}
                  </span>
                ) : <>
                <Field label={t("طريقة الدفع")}>
                  <select value={laterReceive ? "credit" : paymentMode} onChange={(e) => setPaymentMode(e.target.value as "cash" | "credit")} aria-label={t("طريقة الدفع")} disabled={laterReceive} title={laterReceive ? t("الدفع النقدي مع الاستلام اللاحق يتم من شاشة المدفوعات بعد الاستلام") : undefined}>
                    <option value="cash" disabled={laterReceive}>{t("نقدي")}</option>
                    <option value="credit">{t("آجل")}</option>
                  </select>
                </Field>
                {paymentMode === "cash" && !laterReceive && <Field label={t("اسم الخزينة")}>
                  <select value={safeId} onChange={(e) => setSafeId(e.target.value)} required aria-label={t("اسم الخزينة")}>
                    <option value="">{t("— اختر الخزينة —")}</option>
                    {(safes.data ?? []).filter((safe) => safe.is_active).map((safe) => <option key={safe.id} value={safe.id}>{safe.name}</option>)}
                  </select>
                </Field>}
                </>}
              </> : <>
                {!isPurchaseOrder && (
                  <Field label={t("نوع المستند")}>
                    <select value={docType} onChange={(e) => setDocType(e.target.value as "order" | "quotation")} aria-label={t("نوع المستند")}>
                      <option value="order">{t("فاتورة (تخصم من المخزون)")}</option>
                      <option value="quotation">{t("عرض سعر (لا يخصم)")}</option>
                    </select>
                  </Field>
                )}
                <Field label={t("مندوب المبيعات")}>
                  <select value={repId} onChange={(e) => setRepId(e.target.value)} aria-label={t("مندوب المبيعات")}>
                    <option value="">{t("— بدون مندوب —")}</option>
                    {(reps.data ?? []).map((rep) => <option key={rep.id} value={rep.id}>{rep.name}</option>)}
                  </select>
                </Field>
                <Field label={t("اسم الخزينة")}>
                  <select value={safeId} onChange={(e) => setSafeId(e.target.value)} aria-label={t("اسم الخزينة")}>
                    <option value="">{t("— اختر الخزينة —")}</option>
                    {(safes.data ?? []).filter((safe) => safe.is_active).map((safe) => <option key={safe.id} value={safe.id}>{safe.name}</option>)}
                  </select>
                </Field>
              </>}
            </div>
          </div>
        </section>

        <div className="card card-pad pos-items-card purchase-order-items">
        <table className="lines">
          <thead>
            <tr>
              <th>{t("المنتج")}</th>
              <th style={{ width: 90 }}>{t("الكمية")}</th>
              <th style={{ width: 130 }}>{cfg.priceLabel}</th>
              <th className="num" style={{ width: 130 }}>
                {t("الإجمالي")}
              </th>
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
                    <input type="number" min="1" step="1" value={l.quantity} onChange={(e) => patch(l.key, { quantity: e.target.value })} aria-label={t("الكمية")} />
                  </td>
                  <td>
                    <input type="number" min="0" step="0.01" value={l.price} onChange={(e) => patch(l.key, { price: e.target.value })} aria-label={cfg.priceLabel} />
                  </td>
                  <td className="num">{money(lineTotal(l))}</td>
                  <td>
                    {lines.length > 1 && (
                      <button type="button" className="icon-btn" onClick={() => setLines((ls) => ls.filter((x) => x.key !== l.key))} aria-label={t("delete السطر")}>
                        ✕
                      </button>
                    )}
                    {cfg.priceField === "unit_price" && p && Number(l.quantity) > p.quantity && (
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
        {edit && lines.length === 0 && <p className="muted" style={{ fontSize: 13, margin: "6px 0" }}>{t("جارٍ تحميل الأصناف…")}</p>}
        <button type="button" className="btn btn-sm" onClick={() => setLines((ls) => [...ls, newLine()])}>
          {t("+ إضافة سطر")}
        </button>
        </div>

        <section className="card card-pad pos-summary-card purchase-order-summary">
          <div className="purchase-cost-breakdown">
            <div className="pos-summary-total">
              <span className="label">{t("إجمالي الأصناف")}</span>
              <strong>{money(total)}</strong>
            </div>
            {isPurchaseOrder && (
              <Field label={t("الخصم")}>
                <div className="pos-discount-inputs">
                  <select value={discountMode} onChange={(e) => setDiscountMode(e.target.value as "amount" | "percent")} aria-label={t("نوع الخصم")}>
                    <option value="amount">{t("قيمة")}</option>
                    <option value="percent">{t("نسبة مئوية")}</option>
                  </select>
                  <input dir="ltr" type="number" min="0" max={discountMode === "percent" ? 100 : total} step="0.01" value={discountValue} onChange={(e) => setDiscountValue(e.target.value)} aria-label={t("قيمة الخصم")} placeholder={discountMode === "percent" ? "0%" : "0.00"} />
                </div>
                <span className="field-hint">{t("قيمة الخصم: ")}{money(discountAmount)}</span>
                {!validDiscount && <span className="field-hint low">{t("الخصم لا يتجاوز إجمالي الأصناف.")}</span>}
              </Field>
            )}
            <Field label={t("العملة")} hint={t("اختياري — الافتراضي جنيه. الدفاتر تبقى بالجنيه دائمًا")}>
              <select value={currencyId} onChange={(e) => pickCurrency(e.target.value)}>
                <option value="">{t("جنيه مصري (EGP)")}</option>
                {(currencies.data ?? []).filter((x) => x.is_active).map((x) => (
                  <option key={x.id} value={x.id}>{x.code} — {x.name}</option>
                ))}
              </select>
            </Field>
            {currencyId && (
              <Field label={t("سعر الصرف")} hint={`${t("الفاتورة الأجنبية ≈")} ${money(netInvoice / (Number(fxRate) || 1))} ${selectedCurrency?.code ?? ""}`}>
                <input dir="ltr" type="number" step="0.000001" min={0.000001} value={fxRate} onChange={(e) => setFxRate(e.target.value)} />
              </Field>
            )}
            <Field label={t("ضريبة القيمة المضافة")}>
              <select value={taxEnabled ? "with-tax" : "without-tax"} onChange={(e) => setTaxEnabled(e.target.value === "with-tax")} aria-label={t("تطبيق ضريبة القيمة المضافة")}>
                <option value="with-tax">{t("بالضريبة (14%)")}</option>
                <option value="without-tax">{t("بدون ضريبة")}</option>
              </select>
              <span className="field-hint">{t("قيمة الضريبة: ")}{money(vatAmount)}</span>
            </Field>
            <div className="pos-summary-total pos-summary-net">
              <span className="label">{t("صافي قيمة الفاتورة")}</span>
              <strong>{money(netInvoice)}</strong>
            </div>
          </div>
          {!isPurchaseOrder && (
            <Field label={t("مندوب المبيعات")}>
              <select value={repId} onChange={(e) => setRepId(e.target.value)} aria-label={t("مندوب المبيعات")}>
                <option value="">{t("— بدون مندوب —")}</option>
                {(reps.data ?? []).filter((r) => r.is_active).map((r) => (
                  <option key={r.id} value={r.id}>{r.name}</option>
                ))}
              </select>
            </Field>
          )}
          <Field label={t("ملاحظات")}>
            <textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
          {isPurchaseOrder && !edit && (
            <Field label={t("طريقة الاستلام")} hint={laterReceive ? t("تُحفظ كمسودة — استلم كليًا أو جزئيًا من تفاصيل الفاتورة عند وصول البضاعة.") : t("يتم استلام البضاعة وتحديث المخزون فور حفظ الفاتورة.")}>
              <select value={laterReceive ? "later" : "now"} onChange={(e) => setLaterReceive(e.target.value === "later")} aria-label={t("طريقة الاستلام")}>
                <option value="now">{t("استلام فوري (كما هو متعارف)")}</option>
                <option value="later">{t("استلام لاحق — مسودة (يدعم الاستلام الجزئي)")}</option>
              </select>
            </Field>
          )}
          <p className="muted" style={{ fontSize: 13, textAlign: "center", margin: "4px 0 0" }}>
            {edit
              ? edit.status === "received"
                ? t("تعديل أمر مستلم: يُخصم الاستلام القديم ويُعاد الجديد — تأكد أن الأصناف المُستلمة لم تُصرف بعد.")
                : t("تعديل مسودة شراء — الأرصدة لا تتغير. عند وصول البضاعة استلم من تفاصيل الفاتورة.")
              : cfg.partyField === "customer_id"
              ? t("تُحفظ كمسودة مبيعات بدون أي خصم من الأرصدة — التحويل إلى فاتورة مبيعات هو الذي يخصم المخزون.")
              : laterReceive ? t("تُحفظ كمسودة شراء بلا حركة مخزون حتى الاستلام.")
              : t("يتم استلام البضاعة وتحديث المخزون فور حفظ الفاتورة.")}
          </p>
          <div className="pos-summary-actions">
            <button className="btn btn-primary pos-summary-primary" disabled={busy || !valid}>
              {busy ? t("جارٍ الحفظ…") : edit ? t("حفظ التعديلات") : cfg.partyField === "customer_id" ? t("حفظ المسودة") : t("🖨 حفظ وطباعة")}
            </button>
            <button type="button" className="btn" onClick={onClose}>{t("إلغاء")}</button>
          </div>
        </section>
      </form>
    </Modal>
  );
}

// -------------------------------------------------------------- order detail
// PDF printing is shared: api.printPdf(path) sends the document to the browser print dialog.

function OrderDetail({
  cfg,
  order,
  partyName,
  warehouseName,
  onClose,
  onChanged,
}: {
  cfg: KindConfig;
  order: Order;
  partyName: string;
  warehouseName: string;
  onClose: () => void;
  onChanged: () => void;
}) {
  const { busy, error, run } = useAction();
  const { t } = useI18n();
  const isDraft = order.status === "draft";
  const isSales = cfg.partyField === "customer_id";
  const [returning, setReturning] = useState(false);
  const [receiving, setReceiving] = useState(false);

  const transition = (path: string, confirmText: string) => {
    if (!confirm(confirmText)) return;
    void run(async () => {
      await api.post(`${cfg.path}/${order.id}/${path}`);
      onChanged();
    });
  };

  // تفكيك الإجمالي كما يُخزَّن عند الإنشاء: الصافي = الإجمالي − الخصم + الضريبة
  const discountAmt = Number(order.discount_amount ?? 0);
  const taxAmt = Number(order.tax_amount ?? 0);
  const gross = Number(order.total_amount) + discountAmt - taxAmt;

  return (
    <Modal title={`${cfg.orderWord} #${order.id}`} onClose={onClose} fullscreen>
      <Alert>{error}</Alert>
      <div className="purchase-order-editor">
        <section className="quotation-editor" aria-label={t("بيانات الفاتورة")}>
          <header className="quotation-editor-head">
            <h2>{cfg.orderWord} #{order.id}</h2>
            <div>{cfg.partyField === "customer_id" ? t("رقم المسودة") : t("رقم الفاتورة")}: <strong>#{order.id}</strong></div>
            <div>{t("التاريخ: ")}<strong>{dateTime(order.created_at)}</strong></div>
          </header>
          <div className="quotation-editor-meta pos-document-meta">
            <div className="quotation-meta-column">
              <Field label={cfg.partyLabel}>
                <input readOnly value={partyName} />
              </Field>
              <Field label={t("اسم المخزن")}>
                <input readOnly value={warehouseName} />
              </Field>
              {order.safe_name !== undefined && order.safe_name !== null && (
                <Field label={t("اسم الخزينة")}>
                  <input readOnly value={order.safe_name} />
                </Field>
              )}
            </div>
            <div className="quotation-meta-column">
              <Field label={t("الحالة")}>
                <div style={{ minHeight: 38, display: "flex", alignItems: "center", gap: 6 }}>
                  <StatusBadge status={order.status} />
                  {order.reserved && <span className="badge badge-warn">🔒 {t("محجوز")}</span>}
                </div>
              </Field>
              {order.payment_status && (
                <Field label={t("السداد")}>
                  <div style={{ minHeight: 38, display: "flex", alignItems: "center" }}>
                    <PaymentBadge status={order.payment_status} />
                  </div>
                </Field>
              )}
              {order.rep_name !== undefined && (
                <Field label={t("مندوب المبيعات")}>
                  <input readOnly value={order.rep_name ?? "—"} />
                </Field>
              )}
            </div>
          </div>
        </section>

        <div className="card card-pad pos-items-card purchase-order-items">
          <table className="lines">
            <thead>
              <tr>
                <th>{t("المنتج")}</th>
                <th style={{ width: 90 }} className="num">{t("الكمية")}</th>
                {!isSales && <th style={{ width: 130 }} className="num">{t("المُستلم")}</th>}
                <th style={{ width: 130 }} className="num">{cfg.priceLabel}</th>
                <th className="num">{t("الإجمالي")}</th>
              </tr>
            </thead>
            <tbody>
              {order.items.map((it) => {
                const price = it[cfg.priceField] ?? "0";
                return (
                  <tr key={it.id}>
                    <td>{it.product_name ?? `#${it.product_id}`}</td>
                    <td className="num">{num(it.quantity)}</td>
                    {!isSales && (
                      <td className="num" style={{ fontWeight: (it.received_quantity ?? 0) > 0 ? 700 : 400 }}>
                        {num(it.received_quantity ?? 0)}
                      </td>
                    )}
                    <td className="num">{money(price)}</td>
                    <td className="num">{money(Number(price) * it.quantity)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        <section className="card card-pad pos-summary-card purchase-order-summary">
          <div className="purchase-cost-breakdown">
            <div className="pos-summary-total">
              <span className="label">{t("إجمالي الأصناف")}</span>
              <strong>{money(gross)}</strong>
            </div>
            {discountAmt > 0 && (
              <div className="pos-summary-total">
                <span className="label">{t("الخصم")}</span>
                <strong>{money(order.discount_amount)}</strong>
              </div>
            )}
            {taxAmt > 0 && (
              <div className="pos-summary-total">
                <span className="label">{t("ضريبة القيمة المضافة")}</span>
                <strong>{money(order.tax_amount)}</strong>
              </div>
            )}
            <div className="pos-summary-total pos-summary-net">
              <span className="label">{t("صافي قيمة الفاتورة")}</span>
              <strong>{money(order.total_amount)}</strong>
            </div>
          </div>
          {order.payment_status && (
            <p style={{ margin: "12px auto 0", textAlign: "center" }}>
              {t("السداد: ")}<PaymentBadge status={order.payment_status} /> · {t("المسدد: ")}<b>{money(order.paid_amount)}</b> · {t("المتبقي: ")}<b>{money(order.balance_due)}</b>
              <span className="muted" style={{ display: "block", fontSize: 12 }}>
                {t("تُوزَّع المدفوعات تلقائياً على الأقدم أولاً (رصيد أول المدة ثم الفواتير بترتيب تأكيدها).")}
              </span>
            </p>
          )}
          {order.notes && (
            <Field label={t("ملاحظات")}>
              <textarea readOnly rows={2} value={order.notes} />
            </Field>
          )}
        </section>
      </div>

      <div className="form-actions" style={{ marginBottom: 4 }}>
        <button className="btn" disabled={busy} onClick={() => void run(() => api.printPdf(`${cfg.path}/${order.id}/pdf`))}>
          {t("🖨 طباعة")}
        </button>
        {isSales && (
          <button className="btn" disabled={busy} title={t("إرسال الفاتورة للعميل على واتساب")}
            onClick={() => void sendInvoiceWhatsApp(cfg, order.id, partyName)}>
            💬 واتساب
          </button>
        )}
        <button className="btn" disabled={busy} onClick={() => void run(() => api.download(`${cfg.path}/${order.id}/pdf`, `${cfg.docPrefix}-${order.id}.pdf`))}>
          {t("⬇ تنزيل PDF")}
        </button>
        <button className="btn" disabled={busy} onClick={() => void run(() => api.download(`${cfg.path}/${order.id}/xlsx`, `${cfg.docPrefix}-${order.id}.xlsx`))}>
          {t("⬇ تنزيل Excel")}
        </button>
      </div>

      {isDraft ? (
        <div className="form-actions">
          {isSales ? (
            <>
              <button
                className="btn btn-primary"
                disabled={busy}
                onClick={() => transition(cfg.commit.path, cfg.commit.confirmText)}
              >
                ✅ {cfg.commit.label}
              </button>
              {order.reserved ? (
                <button
                  className="btn"
                  title={t("تحرير الحجز — تعود الكمية إلى «متاح للبيع»")}
                  disabled={busy}
                  onClick={() => void run(async () => {
                    await api.del(`/sales-orders/${order.id}/reserve`);
                    onChanged();
                  })}
                >
                  🔓 {t("تحرير الحجز")}
                </button>
              ) : (
                <button
                  className="btn btn-success"
                  title={t("حجز الكميات للمسودة — تُخصم من «متاح للبيع» حتى التأكيد أو التحرير")}
                  disabled={busy}
                  onClick={() => void run(async () => {
                    await api.post(`/sales-orders/${order.id}/reserve`, {});
                    onChanged();
                  })}
                >
                  🔒 {t("حجز المخزون")}
                </button>
              )}
              <button
                className="btn btn-success"
                title={t("نسخة رسمية من بيان الأسعار — بدون أي خصم من الأرصدة")}
                disabled={busy}
                onClick={() => void run(() => api.download(`${cfg.path}/${order.id}/quotation.pdf`, `quotation-SO-${order.id}.pdf`))}
              >
                {t("🧾 تحويل إلى بيان أسعار مبيعات")}
              </button>
              <button className="btn btn-danger" disabled={busy} onClick={() => transition("cancel", `${t("إلغاء ")}${cfg.orderWord}${t("؟ لا يمكن التراجع.")}`)}>
                {t("إلغاء ")}{cfg.orderWord}
              </button>
            </>
          ) : (
            <>
              <button className="btn btn-primary" disabled={busy} onClick={() => transition(cfg.commit.path, cfg.commit.confirmText)}>
                {cfg.commit.label}
              </button>
              <button className="btn btn-success" disabled={busy} onClick={() => setReceiving(true)}>
                📦 {t("استلام جزئي")}
              </button>
              <button className="btn btn-danger" disabled={busy} onClick={() => transition("cancel", `${t("إلغاء ")}${cfg.orderWord}${t("؟ لا يمكن التراجع.")}`)}>
                {t("إلغاء ")}{cfg.orderWord}
              </button>
            </>
          )}
        </div>
      ) : (
        <>
          <p className="muted" style={{ marginBottom: 8 }}>
            {order.status === "cancelled" ? `${cfg.orderWord}${t(" ملغاة.")}` : isSales ? t("تم تحويل المسودة إلى فاتورة مبيعات وخصم الكميات من الأرصدة.") : `${t("تم تنفيذ ")}${cfg.orderWord}${t(" وتحديث المخزون.")}`}
          </p>
          {order.status === "partial" && !isSales && (
            <div className="form-actions">
              <button className="btn btn-primary" disabled={busy} onClick={() => setReceiving(true)}>
                📦 {t("استلام جزئي")}
              </button>
            </div>
          )}
          {order.status === cfg.doneStatus && order.items.some((i) => i.quantity > (i.returned_quantity ?? 0)) && (
            <div className="form-actions">
              <button className="btn" onClick={() => setReturning(true)}>
                {t("↩ تسجيل ")}{cfg.returnWord}
              </button>
            </div>
          )}
        </>
      )}
      {receiving && (
        <PartialReceiveDialog
          order={order}
          onClose={() => setReceiving(false)}
          onDone={() => {
            setReceiving(false);
            onChanged();
          }}
        />
      )}
      {returning && (
        <ReturnDialog
          cfg={cfg}
          order={order}
          onClose={() => setReturning(false)}
          onDone={() => {
            setReturning(false);
            onChanged();
          }}
        />
      )}
    </Modal>
  );
}

// -------------------------------------------------------------- partial receive

function PartialReceiveDialog({
  order,
  onClose,
  onDone,
}: {
  order: Order;
  onClose: () => void;
  onDone: () => void;
}) {
  const { t } = useI18n();
  const { busy, error, run } = useAction();
  const [qtys, setQtys] = useState<Record<number, string>>(() =>
    Object.fromEntries(order.items.map((it) => [it.id, String(Number((it.quantity - (it.received_quantity ?? 0)).toFixed(3)))])),
  );
  // أصناف متتبعة بالأرقام التسلسلية: خانة إدخال الأرقام لكل بند (إلزامية بمقدار الكمية)
  const [serials, setSerials] = useState<Record<number, string>>({});
  const tracked = useFetch(
    () => Promise.all(order.items.map((it) => api.get<Product>(`/products/${it.product_id}`))).then((ps) => new Map(ps.filter((p) => p.serial_tracking).map((p) => [p.id, p]))),
    `tracked-${order.id}`,
  );
  const lines = order.items
    .map((it) => ({ it, qty: Number(qtys[it.id] ?? "0") }))
    .filter((l) => l.qty > 0)
    .map((l) => ({ product_id: l.it.product_id, quantity: l.qty }));
  const over = order.items.some((it) => Number(qtys[it.id] ?? "0") > Number((it.quantity - (it.received_quantity ?? 0)).toFixed(3)));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (lines.length === 0 || over) return;
    void run(async () => {
      const serialMap: Record<number, string[]> = {};
      for (const [pidS, raw] of Object.entries(serials)) {
        const list = raw.split(/[\n,،\s]+/).map((s) => s.trim()).filter(Boolean);
        if (list.length > 0) serialMap[Number(pidS)] = list;
      }
      await api.post(`/purchase-orders/${order.id}/receive-partial`, {
        items: lines,
        ...(Object.keys(serialMap).length > 0 ? { serials: serialMap } : {}),
      });
      onDone();
    });
  };

  return (
    <Modal title={`${t("استلام جزئي")} — ${t("الفاتورة")} #${order.id}`} onClose={onClose}>
      <form onSubmit={submit}>
        <Alert>{error || tracked.error}</Alert>
        <p className="muted" style={{ marginTop: 0 }}>
          {t("استلم الكميات الواصلة فعليًا — يمكن تكرار الاستلام حتى اكتمال الفاتورة. التجاوز فوق المطلوب يحتاج صلاحية خاصة.")}
        </p>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("المنتج")}</th>
                <th className="num">{t("المطلوب")}</th>
                <th className="num">{t("المُستلم")}</th>
                <th className="num">{t("كمية الاستلام")}</th>
              </tr>
            </thead>
            <tbody>
              {order.items.map((it) => {
                const remaining = Number((it.quantity - (it.received_quantity ?? 0)).toFixed(3));
                const isTracked = tracked.data?.get(it.product_id) != null;
                return (
                  <tr key={it.id}>
                    <td>
                      {it.product_name ?? `#${it.product_id}`}
                      {isTracked && <span className="badge badge-warn" style={{ marginInlineStart: 6 }}>🔢 {t("تسلسلي")}</span>}
                    </td>
                    <td className="num">{num(it.quantity)}</td>
                    <td className="num">{num(it.received_quantity ?? 0)}</td>
                    <td className="num">
                      <input
                        type="number"
                        min="0"
                        step="0.001"
                        style={{ width: 100 }}
                        value={qtys[it.id] ?? ""}
                        aria-label={`${t("كمية الاستلام ")}${it.product_name ?? it.product_id}`}
                        onChange={(e) => setQtys((q) => ({ ...q, [it.id]: e.target.value }))}
                      />
                      {Number(qtys[it.id] ?? "0") > remaining && (
                        <div className="muted" style={{ color: "var(--danger)" }}>
                          {t("المتبقي ")}{num(remaining)}{t(" فقط")}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {tracked.data && tracked.data.size > 0 && (
          <>
            {order.items.filter((it) => tracked.data?.get(it.product_id) != null).map((it) => (
              <Field key={it.id} label={`🔢 ${t("أرقام ")}${it.product_name ?? it.product_id}`} hint={t("رقم في كل سطر — إلزامية بمقدار كمية الاستلام لهذا الصنف المتتبع.")}>
                <textarea
                  rows={2}
                  dir="ltr"
                  value={serials[it.id] ?? ""}
                  aria-label={`${t("أرقام ")}${it.product_name ?? it.product_id}`}
                  onChange={(e) => setSerials((s) => ({ ...s, [it.product_id]: e.target.value }))}
                />
              </Field>
            ))}
          </>
        )}
        <div className="actions">
          <button className="btn btn-primary" disabled={busy || lines.length === 0 || over}>
            {busy ? t("جارٍ الاستلام…") : t("تأكيد الاستلام")}
          </button>
          <button type="button" className="btn" onClick={onClose}>
            {t("إلغاء")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
