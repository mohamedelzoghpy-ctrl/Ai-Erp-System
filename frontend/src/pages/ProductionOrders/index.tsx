/** أوامر التصنيع — غلاف الشاشة: الأوامر والإنتاج والهالك والجدولة وأرضية التشغيل (بعد تقسيم الملف الأصلي). */
import { useState } from "react";
import { api, getToken } from "../../api";
import { toast } from "../../toast";
import { useAuth } from "../../auth";
import { money, num } from "../../format";
import { useAction, useFetch, usePagedList } from "../../hooks";
import { useI18n } from "../../i18n";
import { PRODUCTION_STATUS_LABEL } from "../../types";
import type { MaterialsAvailability, ProductionLine, ProductionOrder, ProductionOrderStatus, Warehouse } from "../../types";
import { Alert, Empty, Field, Loading, Modal, PageHeader, Pager } from "../../ui";
import type { FormEvent } from "react";
import { ProductionDetailsModal } from "./ProductionDetailsModal";
import { ProductionLinesModal } from "./ProductionLinesModal";
import { ProductionOrderForm } from "./ProductionOrderForm";
import { ScheduleBoard } from "./ScheduleBoard";
import { ShopFloor } from "./ShopFloor";

export default function ProductionOrders() {
  const { t } = useI18n();
  const { can } = useAuth(); // بوابة الصلاحيات: أخفِ الأزرار عن من لا يملكها بدل 403 بعد الضغط
  const [search, setSearch] = useState("");
  const searchKey = search.trim();
  const [statusFilter, setStatusFilter] = useState<"" | ProductionOrderStatus>("");
  const [sortBy, setSortBy] = useState<"" | "priority">("");
  // صفحات حقيقية (50/صفحة) بدل limit=1000 صامت — usePagedList (تدقيق 2026-11-19)
  const orders = usePagedList<ProductionOrder>("/production-orders", {
    status: statusFilter || undefined,
    search: searchKey || undefined,
    sort: sortBy || undefined,
  });
  const products = useFetch(() => api.get<{ id: number; name: string; backflush_enabled?: boolean }[]>("/products?limit=1000"), "po-products");
  const warehouses = useFetch(() => api.get<Warehouse[]>("/warehouses?limit=500"), "po-warehouses");
  const suppliers = useFetch(() => api.get<{ id: number; name: string }[]>("/suppliers?limit=500"), "po-suppliers");
  const [showForm, setShowForm] = useState(false);
  const [view, setView] = useState<"orders" | "schedule" | "floor">("orders");
  const [details, setDetails] = useState<number | null>(null);
  const [produceFor, setProduceFor] = useState<ProductionOrder | null>(null);
  const [produceQty, setProduceQty] = useState("");
  const [scrapFor, setScrapFor] = useState<ProductionOrder | null>(null);
  const [scrapQty, setScrapQty] = useState("");
  const [scrapNotes, setScrapNotes] = useState("");
  const [showLines, setShowLines] = useState(false);
  const [confirming, setConfirming] = useState<{ order: ProductionOrder; action: "issue" | "close" | "cancel" | "stop" | "delete"; text: string } | null>(null);
  const act = useAction();
  const lines = useFetch(() => api.get<ProductionLine[]>("/production-lines"), "po-lines");
  const [availabilityFor, setAvailabilityFor] = useState<ProductionOrder | null>(null);
  const availability = useFetch(
    () => (availabilityFor ? api.get<MaterialsAvailability>(`/production-orders/${availabilityFor.id}/materials-availability`) : Promise.resolve(null)),
    `po-avail-${availabilityFor?.id ?? 0}`
  );

  const warehousesList: Warehouse[] = warehouses.data ?? [];
  const ordersList = orders.data ?? [];

  const refresh = () => orders.reload();

  const runAction = (order: ProductionOrder, action: "issue" | "close" | "cancel" | "stop" | "delete") =>
    act.run(async () => {
      if (action === "issue") await api.post(`/production-orders/${order.id}/issue`);
      if (action === "close") await api.post(`/production-orders/${order.id}/close`);
      if (action === "cancel") await api.post(`/production-orders/${order.id}/cancel`);
      if (action === "stop") await api.post(`/production-orders/${order.id}/cancel-running`);
      if (action === "delete") await api.del(`/production-orders/${order.id}`);
      refresh();
    });

  const printCard = (o: ProductionOrder) => {
    void (async () => {
      const res = await fetch(`/api/production-orders/${o.id}/print-card`, {
        headers: getToken() ? { Authorization: `Bearer ${getToken()}` } : {},
      });
      const html = await res.text();
      const f = document.createElement("iframe"); f.style.cssText = "position:fixed;right:0;bottom:0;border:0;width:0;height:0;"; document.body.appendChild(f); const win = f.contentWindow;
      if (win) {
        win.document.write(html);
        win.document.close();
        // احتياط: لو سكريبت الطباعة الجاي من الخادم ما اشتغلش، الصفحة الأم تنادي الطباعة (بدون تكرار)
        setTimeout(() => {
          try {
            const ww = win as Window & { printed?: boolean };
            if (!ww.printed) { ww.printed = true; ww.print(); }
          } catch { /* ignore */ }
        }, 400);
        win.addEventListener("afterprint", () => setTimeout(() => f.remove(), 500));
        setTimeout(() => f.remove(), 120000);
      }
    })().catch((err) => toast((err as Error).message, "error")); // كانت بلا catch — فشل صامت (تدقيق 2026-11-19)
  };

  const doProduce = () => {
    if (!produceFor) return;
    void act.run(async () => {
      await api.post(`/production-orders/${produceFor.id}/produce`, { qty: Number(produceQty) });
      setProduceFor(null);
      setProduceQty("");
      refresh();
    });
  };

  const doScrap = (e: FormEvent) => {
    e.preventDefault();
    if (!scrapFor) return;
    void act.run(async () => {
      await api.post(`/production-orders/${scrapFor.id}/scrape`, {
        qty: Number(scrapQty),
        notes: scrapNotes.trim() || null,
      });
      setScrapFor(null);
      setScrapQty("");
      setScrapNotes("");
      refresh();
    });
  };

  // التأخر من الباكند (is_late) — كان الحساب هنا بتاريخ UTC يخطئ بعد 22:00 محليًا
  const isLate = (o: ProductionOrder) => !!o.is_late;

  const badge = (status: ProductionOrderStatus) => (
    <span className={`badge ${status === "completed" ? "badge-confirmed" : status === "cancelled" ? "badge-cancelled" : status === "in_progress" ? "badge-draft" : ""}`}>
      {PRODUCTION_STATUS_LABEL[status]}
    </span>
  );

  return (
    <>
      <PageHeader title={t("أوامر التصنيع")}>
        <div className="production-view-actions">
          <button className={view === "orders" ? "active" : ""} onClick={() => setView("orders")}>
            {t("📋 الأوامر")}
          </button>
          <button className={view === "schedule" ? "active" : ""} onClick={() => setView("schedule")}>
            {t("📅 الجدولة")}
          </button>
          <button className={view === "floor" ? "active" : ""} onClick={() => setView("floor")}>
            {t("🏭 أرضية التشغيل")}
          </button>
          {can("manufacturing.order.create") && (
            <button className="btn btn-primary" onClick={() => setShowForm(true)}>
              {t("+ أمر تصنيع جديد")}
            </button>
          )}
          <button className="btn" onClick={() => setShowLines(true)}>
            {t("⚙️ خطوط الإنتاج")}
          </button>
        </div>
      </PageHeader>

      {view === "schedule" && <ScheduleBoard />}
      {view === "floor" && <ShopFloor />}
      {view === "orders" && (
      <>

      <div className="production-orders-toolbar">
        <label className="production-orders-search">
          <span aria-hidden="true">⌕</span>
          <input
            type="search"
            placeholder={t("بحث برقم الأمر أو المنتج…")}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
        <select
          className="production-status-filter"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value as "" | ProductionOrderStatus)}
        >
          <option value="">{t("كل الحالات")}</option>
          {(Object.keys(PRODUCTION_STATUS_LABEL) as ProductionOrderStatus[]).map((s) => (
            <option key={s} value={s}>{PRODUCTION_STATUS_LABEL[s]}</option>
          ))}
        </select>
        <button
          type="button"
          className={`production-priority-sort${sortBy === "priority" ? " active" : ""}`}
          title={t("الأولوية 1 أعلى — 9 أدنى")}
          onClick={() => setSortBy(sortBy === "priority" ? "" : "priority")}
        >
          ⇅ {sortBy === "priority" ? t("مرتّب بالأولوية") : t("ترتيب بالأولوية")}
        </button>
        <span className="production-orders-count">
          {t("الإجمالي")} <b>{orders.total}</b>
        </span>
      </div>

      <Alert>{orders.error || act.error}</Alert>

      <div className="card table-wrap production-orders-table-card">
        {orders.loading && !orders.data ? (
          <Loading />
        ) : ordersList.length > 0 ? (
          <table className="production-orders-table">
            <thead>
              <tr>
                <th>{t("الرقم")}</th>
                <th>{t("المنتج النهائي")}</th>
                <th className="num">{t("المخطط")}</th>
                <th className="num">{t("المنتج")}</th>
                <th>{t("المورد الصناعي")}</th>
                <th>{t("خط الإنتاج")}</th>
                <th>{t("مخزن الخامات")}</th>
                <th>{t("مخزن الناتج")}</th>
                <th>{t("الخامات")}</th>
                <th>{t("تاريخ الجدولة")}</th>
                <th className="num">{t("المتبقي")}</th>
                <th className="num">{t("الهالك")}</th>
                <th className="num" title={t("الأولوية 1 أعلى — 9 أدنى")}>{t("الأولوية")}</th>
                <th>{t("الحالة")}</th>
                <th>{t("إجراءات")}</th>
              </tr>
            </thead>
            <tbody>
              {ordersList.map((o) => (
                <tr key={o.id} style={o.status === "cancelled" ? { opacity: 0.55 } : undefined}>
                  <td dir="ltr">{o.code}</td>
                  <td>{o.product_name ?? `#${o.product_id}`}</td>
                  <td className="num">{num(o.qty_planned)}</td>
                  <td className="num">{num(o.qty_produced)}</td>
                  <td>{o.subcontractor_name ?? "—"}</td>
                  <td>{o.production_line_name ?? "—"}</td>
                  <td>{o.raw_warehouse_name ?? "—"}</td>
                  <td>{o.output_warehouse_name ?? "—"}</td>
                  <td>
                    {o.materials_available == null ? (
                      <span className="muted">—</span>
                    ) : o.materials_available ? (
                      <span className="badge badge-confirmed">{t("متاحة")}</span>
                    ) : (
                      <span className="badge badge-cancelled">{t("ناقصة")}</span>
                    )}
                  </td>
                  <td>
                    {o.scheduled_date ?? "—"}
                    {isLate(o) && <span className="badge badge-cancelled" style={{ marginInlineStart: 4 }}>{t("متأخر")}</span>}
                  </td>
                  <td className="num">{o.status === "in_progress" ? num(o.qty_planned - o.qty_produced - o.qty_scrapped) : "—"}</td>
                  <td className="num">{o.qty_scrapped ? num(o.qty_scrapped) : "—"}</td>
                  <td className="num">
                    {o.priority != null && o.priority !== 5 ? (
                      <span className={`badge ${o.priority <= 3 ? "badge-cancelled" : "badge-muted"}`} title={t("الأولوية 1 أعلى — 9 أدنى")}>{num(o.priority)}</span>
                    ) : "—"}
                  </td>
                  <td>{badge(o.status)}</td>
                  <td className="actions production-order-actions">
                    <button className="btn-view" onClick={() => setDetails(o.id)}>{t("تفاصيل")}</button>{" "}
                    <button className="btn-print" onClick={() => printCard(o)} title={t("بطاقة للطباعة")}></button>{" "}
                    {o.status === "draft" && (
                      <>
                        <button className="btn btn-sm" onClick={() => setAvailabilityFor(o)}>
                          {t("خامات؟")}
                        </button>{" "}
                        {can("manufacturing.order.issue") && (
                          <button className="btn btn-sm btn-primary" onClick={() => setConfirming({ order: o, action: "issue", text: `${t("بدء تشغيل ")}${o.code}${t("؟ سيتم صرف الخامات من «")}${o.raw_warehouse_name}${t("» حسب قائمة المواد.")}` })}>
                            {t("▶ بدء التشغيل")}
                          </button>
                        )}{" "}
                        {can("manufacturing.order.produce") && (products.data ?? []).find((p) => p.id === o.product_id)?.backflush_enabled && (
                          <button className="btn btn-sm" title={t("منتج Backflush: الإنتاج من المسودة يصرف الخامات آليًا على حجم الإنتاج الفعلي — بلا صرف مسبق")}
                            onClick={() => { setProduceFor(o); setProduceQty(String(o.qty_planned - o.qty_produced - o.qty_scrapped)); }}>
                            {t("⚡ إنتاج آلي")}
                          </button>
                        )}{" "}
                        {can("manufacturing.order.cancel") && (
                          <button className="btn btn-sm" style={{ color: "var(--danger)", borderColor: "var(--danger)" }} onClick={() => setConfirming({ order: o, action: "cancel", text: `${t("إلغاء الأمر ")}${o.code}${t("؟")}` })}>
                            {t("إلغاء")}
                          </button>
                        )}{" "}
                        {can("manufacturing.order.delete") && (
                          <button className="btn-delete" onClick={() => setConfirming({ order: o, action: "delete", text: `${t("حذف الأمر ")}${o.code}${t(" نهائيًا؟")}` })}>
                            حذف
                          </button>
                        )}{" "}
                      </>
                    )}
                    {o.status === "in_progress" && (
                      <>
                        {can("manufacturing.order.produce") && (
                          <button className="btn btn-sm btn-primary" onClick={() => { setProduceFor(o); setProduceQty(String(o.qty_planned - o.qty_produced - o.qty_scrapped)); }}>
                            {t("+ تسجيل إنتاج")}
                          </button>
                        )}{" "}
                        {can("manufacturing.order.produce") && (
                          <button className="btn btn-sm" onClick={() => { setScrapFor(o); setScrapQty("1"); }}>
                            {t("🗑️ هالك")}
                          </button>
                        )}{" "}
                        {can("manufacturing.order.close") && can("manufacturing.order.post") && (
                          <button className="btn btn-sm" onClick={() => setConfirming({ order: o, action: "close", text: `${t("إنهاء الأمر ")}${o.code}${t("؟ الفروق المتبقية سترحّل لمصاريف متنوعة.")}` })}>
                            {t("✔ إنهاء")}
                          </button>
                        )}{" "}
                        {can("manufacturing.order.cancel_running") && o.qty_produced === 0 && o.qty_scrapped === 0 && (
                          <button className="btn btn-sm" style={{ color: "var(--danger)", borderColor: "var(--danger)" }} onClick={() => setConfirming({ order: o, action: "stop", text: `${t("إيقاف الأمر ")}${o.code}${t(" وإرجاع خاماته لمخزنها؟ ستُعكس قيود الأجور تلقائيًا.")}` })}>
                            {t("⏹ إيقاف")}
                          </button>
                        )}
                      </>
                    )}
                    {o.status === "completed" && <span className="muted">{t("مكتمل")}</span>}
                    {o.status === "cancelled" && <span className="muted">—</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{t("لا توجد أوامر تصنيع — اضغط «+ أمر تصنيع جديد» للبدء.")}</Empty>
        )}
      </div>
      {(orders.pages ?? 1) > 1 && <Pager list={orders} />}
      </>
      )}

      {showForm && (
        <ProductionOrderForm
          products={products.data ?? []}
          warehouses={warehousesList}
          suppliers={suppliers.data ?? []}
          lines={lines.data ?? []}
          onClose={() => setShowForm(false)}
          onSaved={() => { setShowForm(false); refresh(); }}
        />
      )}

      {details && (
        <ProductionDetailsModal orderId={details} onClose={() => setDetails(null)} onChanged={() => orders.reload()} />
      )}

      {produceFor && (
        <Modal title={`${t("تسجيل إنتاج — ")}${produceFor.code}`} onClose={() => { setProduceFor(null); setProduceQty(""); }}>
          <form onSubmit={(e: FormEvent) => { e.preventDefault(); doProduce(); }}>
            <Alert>{act.error}</Alert>
            <p className="muted" style={{ marginTop: 0, fontSize: 13 }}>
              {t("المنتج: ")}<b>{produceFor.product_name}</b>{t(" · المخطط: ")}<b>{num(produceFor.qty_planned)}</b>{t(" · المنتج حتى الآن: ")}<b>{num(produceFor.qty_produced)}</b>{t(" · الهالك: ")}<b>{num(produceFor.qty_scrapped)}</b>{t(" · المتبقي: ")}<b>{num(produceFor.qty_planned - produceFor.qty_produced - produceFor.qty_scrapped)}</b>
            </p>
            <p className="muted" style={{ fontSize: 13, marginTop: 0 }}>
              {t("رقم الدفعة المقترح تلقائيًا: ")}<b dir="ltr">{produceFor.code}-B{produceFor.batches.length + 1}</b>{t(" — وتظهر في نافذة التفاصيل لفحص الجودة.")}
            </p>
            <Field label={t("كمية الدفعة المنتجة")} hint={`${t("تُضاف إلى «")}${produceFor.output_warehouse_name}${t("»")}`}>
              <input type="number" min="1" max={produceFor.qty_planned - produceFor.qty_produced - produceFor.qty_scrapped} step="1" value={produceQty} onChange={(e) => setProduceQty(e.target.value)} required autoFocus />
            </Field>
            <div className="form-actions">
              <button type="submit" className="btn btn-primary" disabled={act.busy}>{act.busy ? t("جارٍ التسجيل…") : t("تسجيل الإنتاج")}</button>
              <button type="button" className="btn" onClick={() => { setProduceFor(null); setProduceQty(""); }}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}

      {availabilityFor && (
        <Modal title={`${t("توفر الخامات — ")}${availabilityFor.code}`} onClose={() => setAvailabilityFor(null)}>
          {availability.loading && !availability.data ? (
            <Loading />
          ) : availability.data ? (
            <>
              <Alert kind={availability.data.all_available ? "info" : "error"}>
                {availability.data.all_available
                  ? t("✅ كل الخامات متاحة في «") + (availability.data.warehouse_name ?? "") + t("» — يمكن بدء التشغيل.")
                  : `${t("⚠️ نواقص في ")}${availability.data.missing_count}${t(" خامة — أمدّ المخزن أولًا أو عدّل الكمية.")}`}
              </Alert>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr><th>{t("المكوّن")}</th><th className="num">{t("المطلوب")}</th><th className="num">{t("المتاح")}</th><th className="num">{t("تكلفة الوحدة")}</th><th>{t("الحالة")}</th></tr>
                  </thead>
                  <tbody>
                    {availability.data.lines.map((l) => (
                      <tr key={l.component_id}>
                        <td>{l.component_name ?? `#${l.component_id}`}{l.staged && <span className="muted" style={{ fontSize: 11 }}> ({t("مرحلي")})</span>}</td>
                        <td className="num">{num(l.required)}</td>
                        <td className="num">{num(l.available)}</td>
                        <td className="num">{money(l.unit_cost)}</td>
                        <td>{l.enough ? <span className="badge badge-confirmed">{t("متاح")}</span> : <span className="badge badge-cancelled">{t("ناقص")}</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : (
            <Alert>{availability.error}</Alert>
          )}
        </Modal>
      )}

      {scrapFor && (
        <Modal title={`${t("تسجيل هالك — ")}${scrapFor.code}`} onClose={() => { setScrapFor(null); setScrapQty(""); setScrapNotes(""); }}>
          <form onSubmit={doScrap}>
            <Alert>{act.error}</Alert>
            <p className="muted" style={{ marginTop: 0, fontSize: 13 }}>
              {t("المتبقي للتشغيل: ")}<b>{num(scrapFor.qty_planned - scrapFor.qty_produced - scrapFor.qty_scrapped)}</b>{t(" — الكمية الهالكة تُرحّل من WIP لمصروف هالك ولا تُنتج.")}
            </p>
            <Field label={t("كمية الهالك")}>
              <input type="number" min="1" max={scrapFor.qty_planned - scrapFor.qty_produced - scrapFor.qty_scrapped} step="1" value={scrapQty} onChange={(e) => setScrapQty(e.target.value)} required autoFocus />
            </Field>
            <Field label={t("ملاحظات")} hint={t("سبب الهالك (اختياري)")}>
              <input value={scrapNotes} onChange={(e) => setScrapNotes(e.target.value)} maxLength={200} />
            </Field>
            <div className="form-actions">
              <button type="submit" className="btn-delete" disabled={act.busy}>
                {act.busy ? t("جارٍ التسجيل…") : t("تسجيل الهالك")}
              </button>
              <button type="button" className="btn" onClick={() => { setScrapFor(null); setScrapQty(""); setScrapNotes(""); }}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}

      {showLines && (
        <ProductionLinesModal onClose={() => setShowLines(false)} onChanged={() => lines.reload()} />
      )}

      {confirming && (
        <Modal title={t("تأكيد الإجراء")} onClose={() => setConfirming(null)}>
          <Alert>{act.error}</Alert>
          <p style={{ margin: "0 0 6px" }}>{confirming.text}</p>
          <div className="form-actions" style={{ marginTop: 14 }}>
            <button
              className="btn"
              style={confirming.action === "issue" ? { color: "#fff", background: "var(--primary, #2563eb)" } : { color: "#fff", background: "var(--danger)" }}
              disabled={act.busy}
              onClick={() => { const { order, action } = confirming; void runAction(order, action).then(() => setConfirming(null)); }}
            >
              {act.busy ? t("…") : t("تأكيد")}
            </button>
            <button type="button" className="btn" onClick={() => setConfirming(null)}>
              {t("إلغاء")}
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
