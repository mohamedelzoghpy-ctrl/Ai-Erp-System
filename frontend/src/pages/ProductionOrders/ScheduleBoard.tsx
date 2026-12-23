// The grid and its waiting list must cover every page, including older priority orders.
async function schedulePages(query: string) {
  const orders = new Map<number, ProductionOrder>();
  const limit = 300;
  let skip = 0;
  for (;;) {
    const page = await api.getPage<ProductionOrder>(
      "/production-orders?" + query + "&sort=priority&limit=" + limit + "&skip=" + skip
    );
    for (const order of page.items) orders.set(order.id, order);
    skip += page.items.length;
    if (skip >= page.total) {
      if (orders.size !== page.total) throw new Error("تغيّرت الأوامر أثناء التحميل. حدّث الجدول.");
      return Array.from(orders.values());
    }
    if (!page.items.length) throw new Error("تعذّر تحميل كل الأوامر. حدّث الجدول.");
  }
}

/** لوحة الجدولة الأسبوعية — سحب وإفلات الأوامر على الأيام وخطوط الإنتاج مع مؤشر الحمل (مقسّم من ProductionOrders.tsx). */
import { ShiftPlanner, SlotTable } from "./ShiftPlanner";
import { Fragment, useState } from "react";
import { api } from "../../api";
import { useAuth } from "../../auth";
import { useI18n } from "../../i18n";
import { useAction, useFetch } from "../../hooks";
import { num } from "../../format";
import { PRODUCTION_STATUS_LABEL } from "../../types";
import type { ProductionLine, ProductionOrder } from "../../types";
import { Alert, Field, Loading, Modal } from "../../ui";

/** لوحة الجدولة الأسبوعية — سحب وإفلات أوامر التصنيع على أيام الأسبوع وخطوط الإنتاج. */
export function ScheduleBoard() {
  const { t } = useI18n();
  const { can } = useAuth();
  const canSchedule = can("manufacturing.order.schedule");
  const weekStartOf = (d: Date) => { const x = new Date(d); x.setHours(0, 0, 0, 0); x.setDate(x.getDate() - ((x.getDay() - 6 + 7) % 7)); return x; };
  const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const [weekStart, setWeekStart] = useState(() => weekStartOf(new Date()));
  const days = Array.from({ length: 7 }, (_, i) => { const d = new Date(weekStart); d.setDate(d.getDate() + i); return d; });
  const from = iso(days[0]);
  const to = iso(days[6]);
  const todayIso = iso(new Date());
  const dayNames = [t("السبت"), t("الأحد"), t("الاثنين"), t("الثلاثاء"), t("الأربعاء"), t("الخميس"), t("الجمعة")];

  const week = useFetch(() => schedulePages(`scheduled_from=${from}&scheduled_to=${to}`), `sched-week-${from}`);
  const pool = useFetch(() => schedulePages("scheduled=false&schedulable=true"), "sched-pool");
  const lines = useFetch(() => api.get<ProductionLine[]>("/production-lines"), "sched-lines");

  const { busy, error, run } = useAction();
  const [refreshKey, setRefreshKey] = useState(0);
  const [dragId, setDragId] = useState<number | null>(null);
  const [dragOver, setDragOver] = useState<string | null>(null);
  const [editing, setEditing] = useState<ProductionOrder | null>(null);
  const [editDate, setEditDate] = useState("");
  const [editLine, setEditLine] = useState("");

  const schedulable = (o: ProductionOrder) => o.status === "draft" || o.status === "in_progress";

  const schedule = (orderId: number, date: string | null, lineId: number | null) =>
    run(async () => {
      await api.put(`/production-orders/${orderId}/schedule`, { scheduled_date: date, production_line_id: lineId });
      week.reload();
      pool.reload();
      setRefreshKey(k=>k+1);
      setEditing(null);
    });

  const chip = (o: ProductionOrder) => (
    <div
      key={o.id}
      className={`sched-chip sched-${o.status}${dragId === o.id ? " dragging" : ""}`}
      draggable={canSchedule && schedulable(o) && !o.shift_plan?.length}
      onDragStart={() => setDragId(o.id)}
      onDragEnd={() => { setDragId(null); setDragOver(null); }}
      onClick={() => { setEditing(o); setEditDate(o.scheduled_date ?? ""); setEditLine(o.production_line_id ? String(o.production_line_id) : ""); }}
      title={`${o.code} · ${PRODUCTION_STATUS_LABEL[o.status]}${o.production_line_name ? ` · ${o.production_line_name}` : ""}`}
    >
      <b dir="ltr">{o.code}</b>
      {o.priority === 1 && <small>أولوية ١</small>}
      <span>{o.product_name ?? `#${o.product_id}`}</span>
      {!!o.shift_plan?.length && <small>وردية · {o.shift_plan[0].start.slice(11,16)}</small>}
      <span className="sched-qty">{num(o.qty_planned)}</span>
    </div>
  );

  const linesList = lines.data ?? [];
  const [search, setSearch] = useState("");
  const waiting = (pool.data ?? []).filter(schedulable);
  const poolList = waiting.filter(o => [o.code, o.product_name].some(
    field => field?.toLowerCase().includes(search.trim().toLowerCase())
  ));
  const rows: { label: string; lineId: number | null }[] = [
    { label: t("بدون خط"), lineId: null },
    ...linesList.map((l) => ({ label: l.name, lineId: l.id })),
  ];

  return (
    <div className="sched-board">
      {canSchedule && <ShiftPlanner lines={linesList} from={from} refreshKey={refreshKey} onApplied={day=>{
        setWeekStart(weekStartOf(new Date(day+"T12:00:00")));
        setRefreshKey(k=>k+1);
        pool.reload();
        week.reload();
      }}/>}
      {error && <Alert kind="error">{error}</Alert>}
      <div className="sched-controls">
        <button type="button" className="btn btn-sm" onClick={() => { const d = new Date(weekStart); d.setDate(d.getDate() - 7); setWeekStart(d); }}>‹</button>
        <b dir="ltr">{from} — {to}</b>
        <button type="button" className="btn btn-sm" onClick={() => setWeekStart(weekStartOf(new Date()))}>{t("هذا الأسبوع")}</button>
        <button type="button" className="btn btn-sm" onClick={() => { const d = new Date(weekStart); d.setDate(d.getDate() + 7); setWeekStart(d); }}>›</button>
        <button type="button" className="btn btn-sm" onClick={() => { pool.reload(); week.reload(); setRefreshKey(k=>k+1); }}>تحديث الجدول</button>
        {(pool.error || week.error) && <Alert kind="error">{pool.error || week.error}</Alert>}
        {pool.loading && !pool.data ? <Loading /> : pool.error ? null : (
          <span className="sched-pool">
            <b>{t("بانتظار الجدولة")} ({poolList.length} / {waiting.length})</b>
            <input aria-label="بحث في انتظار الجدولة" type="search" placeholder="رقم الأمر أو المنتج" value={search} onChange={e=>setSearch(e.target.value)} />
            {poolList.length ? poolList.map(chip) : waiting.length ? <small>لا توجد نتائج مطابقة</small> : <small>{t("لا أوامر بانتظار الجدولة ✓")}</small>}
          </span>
        )}
        {!canSchedule && <small className="hint">{t("عرض فقط — لا تملك صلاحية الجدولة")}</small>}
      </div>

      <div className="sched-scroll">
        <div className="sched-grid" style={{ gridTemplateColumns: `130px repeat(7, minmax(128px, 1fr))` }}>
          <div className="sched-corner">{t("خط \\ اليوم")}</div>
          {days.map((d, i) => (
            <div key={i} className={`sched-day-head${iso(d) === todayIso ? " today" : ""}`}>
              {dayNames[i]} <small dir="ltr">{iso(d).slice(5)}</small>
            </div>
          ))}
          {rows.map((row) => (
            <Fragment key={row.label + String(row.lineId)}>
              <div className="sched-line-label">{row.label}</div>
              {days.map((d) => {
                const cellDate = iso(d);
                const cellId = `${row.lineId ?? "x"}-${cellDate}`;
                const cellOrders = (week.data ?? []).filter((o) => o.scheduled_date === cellDate && (o.production_line_id ?? null) === row.lineId);
                // The board marks order starts. Multi-day bookings are detailed in the weekly agenda.
                const minutes = cellOrders.reduce((total,o) => total + (o.shift_plan?.length
                  ? o.shift_plan.reduce((n,s)=>n+s.minutes,0) : Number(o.estimated_minutes ?? 0)),0);
                return (
                  <div
                    key={cellId}
                    className={`sched-cell${dragOver === cellId ? " drag-over" : ""}`}
                    onDragOver={(e) => { if (dragId != null) { e.preventDefault(); setDragOver(cellId); } }}
                    onDragLeave={() => setDragOver((s) => (s === cellId ? null : s))}
                    onDrop={(e) => { e.preventDefault(); setDragOver(null); const id = dragId; setDragId(null); if (id != null) void schedule(id, cellDate, row.lineId); }}
                  >
                    {cellOrders.length > 0 && (
                      <div className="sched-load" title="إجمالي مدد الأوامر التي تبدأ في اليوم">
                        {minutes > 0 ? "⏱ " + Math.round(minutes) + " د" : "مدة غير محددة"}
                      </div>
                    )}
                    {cellOrders.map(chip)}
                  </div>
                );
              })}
            </Fragment>
          ))}
        </div>
      </div>

      {editing && (
        <Modal title={`${t("جدولة")} ${editing.code}`} onClose={() => setEditing(null)}>
          {!!editing.shift_plan?.length && <SlotTable slots={editing.shift_plan.map(s=>({...s,code:editing.code,order_id:editing.id}))}/>}
          <form onSubmit={(e) => { e.preventDefault(); void schedule(editing.id, editDate || null, editLine ? Number(editLine) : null); }}>
            {error && <Alert kind="error">{error}</Alert>}
            {!editing.shift_plan?.length && <>
            <Field label={t("تاريخ التشغيل")}>
              <input type="date" dir="ltr" value={editDate} onChange={(e) => setEditDate(e.target.value)} />
            </Field>
            <Field label={t("خط الإنتاج")}>
              <select value={editLine} onChange={(e) => setEditLine(e.target.value)}>
                <option value="">{t("بدون خط")}</option>
                {linesList.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
              </select>
            </Field>
            </>}
            <div className="form-actions">
              {canSchedule && !editing.shift_plan?.length && <button type="submit" className="btn btn-primary" disabled={busy}>{t("حفظ")}</button>}
              {canSchedule && editing.scheduled_date && (!editing.shift_plan?.length || editing.status==="draft") && (
                <button type="button" className="btn-delete" disabled={busy} onClick={() => { if (!editing.shift_plan?.length || window.confirm("إلغاء جميع ورديات هذا الأمر وإعادته إلى قائمة الانتظار؟")) void schedule(editing.id, null, null); }}>{t("إزالة الجدولة")}</button>
              )}
              <button type="button" className="btn" onClick={() => setEditing(null)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
