/** مراكز العمل: CRUD كامل + أداء كل مركز (أوامر/كميات منفذة/هالك/دقائق) — الـbackend جاهز في /work-centers. */
import { useState, type FormEvent } from "react";
import { api } from "../api";
import { num } from "../format";
import { useAction, useFetch } from "../hooks";
import { useI18n } from "../i18n";
import type { WorkCenterPerfOut } from "../types";
import { Alert, Empty, Field, Loading, Modal, PageHeader } from "../ui";

interface WorkCenter {
  id: number;
  name: string;
  capacity_per_hour?: number | null;
  hourly_cost?: string | null;
  notes?: string | null;
  is_active: boolean;
}

export default function WorkCenters() {
  const { t } = useI18n();
  const centers = useFetch(() => api.get<WorkCenter[]>("/work-centers"), "work-centers");
  const perf = useFetch(
    () => api.get<WorkCenterPerfOut>("/production-orders/reports/work-centers"),
    "work-centers-perf"
  );
  const { busy, error, run } = useAction();
  const [msg, setMsg] = useState<string | null>(null);
  const [editing, setEditing] = useState<WorkCenter | null>(null);
  const [showForm, setShowForm] = useState(false);

  const [name, setName] = useState("");
  const [hours, setHours] = useState("8");
  const [capacity, setCapacity] = useState("");
  const [hourlyCost, setHourlyCost] = useState("");
  const [notes, setNotes] = useState("");

  const openCreate = () => {
    setEditing(null);
    setName("");
    setCapacity("");
    setHourlyCost("");
    setNotes("");
    setShowForm(true);
  };

  const openEdit = (wc: WorkCenter) => {
    setEditing(wc);
    setName(wc.name);
    setCapacity(wc.capacity_per_hour ? String(wc.capacity_per_hour) : "");
    setHourlyCost(wc.hourly_cost ? String(wc.hourly_cost) : "");
    setNotes(wc.notes ?? "");
    setShowForm(true);
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    const payload = {
      name: name.trim(),
      capacity_per_hour: capacity ? Number(capacity) : null,
      hourly_cost: hourlyCost || null,
      notes: notes || null,
    };
    void run(async () => {
      if (editing) {
        await api.patch<WorkCenter>(`/work-centers/${editing.id}`, payload);
        setMsg(`✅ ${t("تم تحديث مركز العمل")}`);
      } else {
        await api.post<WorkCenter>("/work-centers", payload);
        setMsg(`✅ ${t("تمت إضافة مركز العمل")}`);
      }
      setShowForm(false);
      centers.reload();
      perf.reload();
    });
  };

  // حذف بمودال تأكيد بدل confirm() الخام (تدقيق 2026-11-19)
  const [deleting, setDeleting] = useState<WorkCenter | null>(null);

  const remove = () => {
    if (!deleting) return;
    void run(async () => {
      await api.del(`/work-centers/${deleting.id}`);
      setMsg(`🗑️ ${t("تم حذف مركز العمل")}`);
      setDeleting(null);
      perf.reload();
      centers.reload();
    });
  };

  const [issuesOnly, setIssuesOnly] = useState(false);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const validHours = Number(hours) >= 1 && Number(hours) <= 24;
  const loads = (perf.data?.loads ?? []).filter(row =>
    (!from || (row.day && row.day >= from)) && (!to || (row.day && row.day <= to)) &&
    (!issuesOnly || !row.active || !row.day || row.unknown_durations || !validHours || row.remaining_minutes > Number(hours) * 60)
  );
  const perfRow = (id: number) => (perf.data?.rows ?? []).find((r) => r.work_center_id === id);
  const centersList = centers.data ?? [];

  return (
    <>
      <PageHeader title={t("🏭 مراكز العمل")}>
        <button className="btn btn-primary" onClick={openCreate}>
          {t("+ مركز عمل")}
        </button>
      </PageHeader>

      {perf.error && <Alert kind="error">{perf.error}</Alert>}
      {!!perf.data?.loads?.length && <section className="card card-pad">
        <h3>حمل التشغيل المتبقي حسب يوم الجدولة</h3>
        <label>ساعات العمل المتاحة يوميًا لكل مركز{" "}
          <input type="number" min="1" max="24" value={hours} onChange={e => setHours(e.target.value)} />
        </label>
        <div style={{display:"flex",gap:12,flexWrap:"wrap",alignItems:"center"}}>
          <label>من تاريخ <input type="date" value={from} onChange={e => setFrom(e.target.value)} /></label>
          <label>إلى تاريخ <input type="date" value={to} onChange={e => setTo(e.target.value)} /></label>
          <label><input type="checkbox" checked={issuesOnly} onChange={e => setIssuesOnly(e.target.checked)} /> الحالات التي تحتاج مراجعة فقط</label>
          <button className="btn" onClick={() => {setFrom("");setTo("");setIssuesOnly(false);}}>مسح التصفية</button>
        </div>
        <p className="muted">تُوزّع الورديات المعتمدة على أيام التشغيل بتوقيت المصنع. تُقدّر بقية الأوامر بزمن العملية أو سعة الماكينة. تغيير الساعات هنا لا يعدّل الجدول.</p>
        {from && to && from > to && <Alert kind="error">تاريخ البداية بعد تاريخ النهاية</Alert>}
        <div className="table-wrap"><table>
          <thead><tr><th>المركز</th><th>التاريخ</th><th>الأوامر</th><th>ساعات مطلوبة</th><th>حالة الطاقة</th></tr></thead>
          <tbody>{!loads.length && <tr><td colSpan={5}>لا توجد أحمال مطابقة للتصفية</td></tr>}
          {loads.map(row => {
            const excess = row.remaining_minutes / 60 - Number(hours);
            const state = !row.active ? "مركز متوقف" : !row.day ? "يلزم تحديد موعد"
              : !validHours ? "راجع الساعات"
              : excess > 0 ? "عجز " + num(excess) + " ساعة"
              : row.unknown_durations ? "زمن غير مكتمل" : "ضمن الطاقة";
            return <tr key={row.work_center_id + ":" + row.day}>
              <td>{row.name}</td><td>{row.day ?? "غير مجدول"}</td><td>{row.order_codes.join("، ")}</td>
              <td>{num(row.remaining_minutes / 60)}{row.unknown_durations > 0 && " + " + row.unknown_durations + " عمليات بلا زمن"}</td>
              <td>{state}</td>
            </tr>;
          })}</tbody>
        </table></div>
      </section>}
      {msg && <Alert kind="info">{msg}</Alert>}
      {error && <Alert kind="error">{error}</Alert>}
      {centers.loading && <Loading />}
      {centers.error && <Alert kind="error">{centers.error}</Alert>}

      {!centers.loading && centersList.length === 0 && <Empty>{t("لا مراكز عمل — أضف أول مركز لتوزيع عمليات التصنيع عليه")}</Empty>}

      {centersList.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("المركز")}</th>
                <th>{t("الطاقة/ساعة")}</th>
                <th>{t("تكلفة الساعة")}</th>
                <th>{t("أوامر منفذة")}</th>
                <th>{t("كمية منفذة")}</th>
                <th>{t("هالك")}</th>
                <th>{t("دقائق مخططة")}</th>
                <th>{t("الحالة")}</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {centersList.map((wc) => {
                const p = perfRow(wc.id);
                return (
                  <tr key={wc.id}>
                    <td>
                      <b>{wc.name}</b>
                      {wc.notes && <div className="muted" style={{ fontSize: 12 }}>{wc.notes}</div>}
                    </td>
                    <td className="num">{wc.capacity_per_hour ? num(wc.capacity_per_hour) : "—"}</td>
                    <td className="num">{wc.hourly_cost ? num(wc.hourly_cost) : "—"}</td>
                    <td className="num">{p ? num(p.orders_count) : "—"}</td>
                    <td className="num">{p ? num(p.qty_done) : "—"}</td>
                    <td className="num">{p ? num(p.qty_scrapped) : "—"}</td>
                    <td className="num">{p ? num(p.planned_minutes) : "—"}</td>
                    <td>
                      <span className={`badge ${wc.is_active ? "badge-confirmed" : "badge-off"}`}>
                        {wc.is_active ? t("نشط") : t("موقوف")}
                      </span>
                    </td>
                    <td>
                      <button className="btn-edit" onClick={() => openEdit(wc)}>{t("تعديل")}</button>{" "}
                      <button className="btn-del" onClick={() => setDeleting(wc)}>{t("حذف")}</button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {showForm && (
        <Modal title={editing ? t("تعديل مركز عمل") : t("مركز عمل جديد")} onClose={() => setShowForm(false)}>
          <form onSubmit={submit}>
            {error && <Alert kind="error">{error}</Alert>}
            <Field label={t("الاسم")}>
              <input value={name} onChange={(e) => setName(e.target.value)} required autoFocus maxLength={150} />
            </Field>
            <Field label={t("الطاقة/ساعة (اختياري)")} hint={t("الكمية القابلة للتنفيذ في الساعة — تستخدم في جدولة الأوامر")}>
              <input type="number" min="0" step="0.01" value={capacity} onChange={(e) => setCapacity(e.target.value)} />
            </Field>
            <Field label={t("تكلفة الساعة (اختياري)")} hint={t("تُرحَّل تلقائياً كتكلفة عمالة على أوامر الإنتاج")}>
              <input type="number" min="0" step="0.01" value={hourlyCost} onChange={(e) => setHourlyCost(e.target.value)} />
            </Field>
            <Field label={t("ملاحظات (اختياري)")}>
              <input value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={200} />
            </Field>
            <div className="form-actions">
              <button type="submit" className="btn btn-primary" disabled={busy}>{t("حفظ")}</button>
              <button type="button" className="btn" onClick={() => setShowForm(false)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}
      {deleting && (
        <Modal title={`${t("حذف مركز العمل")} — ${deleting.name}`} onClose={() => setDeleting(null)}>
          <p style={{ marginTop: 0, fontSize: 13.5 }}>
            {t("هل أنت متأكد من حذف")} <b>{deleting.name}</b>{t("؟ — يُرفض الحذف إن كان المرتبطاً بأوامر إنتاج")}
          </p>
          <div className="form-actions">
            <button type="button" className="btn-delete" disabled={busy} onClick={remove}>{busy ? t("…") : t("تأكيد الحذف")}</button>
            <button type="button" className="btn" onClick={() => setDeleting(null)}>{t("إلغاء")}</button>
          </div>
        </Modal>
      )}
    </>
  );
}
