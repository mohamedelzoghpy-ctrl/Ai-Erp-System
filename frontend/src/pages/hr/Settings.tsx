/** HR — الإعدادات: المسميات والدرجات وأنواع الإجازات والورديات والعطلات
 *  (مقسّم من HR.tsx الأحادي — تدقيق 2026-11-18). */
import { useState } from "react";
import { api } from "../../api";
import { money } from "../../format";
import { useFetch } from "../../hooks";
import { useI18n } from "../../i18n";
import type { HrEmployee, HrGrade, HrHoliday, HrJobTitle, HrLeaveType, HrShift, HrShiftAssignment } from "../../types";
import { ActiveBadge, Alert, Empty, Field, PageHeader } from "../../ui";

type CardList = { data: unknown; loading: boolean; reload: () => void };

/** إعدادات HR: المسميات الوظيفية والدرجات والورديات والإجازات والعطلات. */
export function HrSettings() {
  const { t } = useI18n();
  const useTitles = useFetch(() => api.get<HrJobTitle[]>("/hr/job-titles"), "hr-titles");
  const useGrades = useFetch(() => api.get<HrGrade[]>("/hr/grades"), "hr-grades");
  const [error, setError] = useState<string | null>(null);

  return (
    <>
      <PageHeader title={t("hr.settingsTitle")} />
      <Alert>{error}</Alert>
      <TitlesCard list={useTitles} setError={setError} />
      <GradesCard list={useGrades} setError={setError} />
      <LeaveTypesCard setError={setError} />
      <ShiftsCard setError={setError} />
      <ShiftAssignmentsCard setError={setError} />
      <HolidaysCard setError={setError} />
    </>
  );
}

function TitlesCard({ list, setError }: { list: CardList; setError: (e: string | null) => void }) {
  const { t } = useI18n();
  const [f, setF] = useState({ name: "", min: "", max: "", desc: "" });
  const [busy, setBusy] = useState(false);
  const rows = (list.data as (HrJobTitle[] | null)) ?? [];
  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div style={{ padding: "10px 14px" }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>🏷️ {t("المسميات الوظيفية")}</h2>
      </div>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            await api.post("/hr/job-titles", { name: f.name.trim(), min_salary: f.min || null, max_salary: f.max || null, description: f.desc.trim() || null });
            setF({ name: "", min: "", max: "", desc: "" });
            list.reload();
          } catch (err) {
            setError((err as Error).message);
          } finally {
            setBusy(false);
          }
        }}
        style={{ padding: "0 14px 10px" }}
      >
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end" }}>
          <Field label={t("اسم المسمى*")}>
            <input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required maxLength={150} />
          </Field>
          <Field label={t("حد أدنى للراتب")}>
            <input dir="ltr" inputMode="decimal" value={f.min} onChange={(e) => setF({ ...f, min: e.target.value.replace(/[^0-9.]/g, "") })} />
          </Field>
          <Field label={t("حد أقصى للراتب")}>
            <input dir="ltr" inputMode="decimal" value={f.max} onChange={(e) => setF({ ...f, max: e.target.value.replace(/[^0-9.]/g, "") })} />
          </Field>
          <Field label={t("وصف")}>
            <input value={f.desc} onChange={(e) => setF({ ...f, desc: e.target.value })} />
          </Field>
          <button type="submit" className="btn btn-primary" disabled={busy || !f.name.trim()}>{"+ "}{t("إضافة")}</button>
        </div>
      </form>
      <div className="table-wrap">
        {rows.length > 0 ? (
          <table>
            <thead>
              <tr><th>{t("الاسم")}</th><th className="num">{t("حد أدنى")}</th><th className="num">{t("حد أقصى")}</th><th>{t("الحالة")}</th><th /></tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td>{r.name}</td>
                  <td className="num">{r.min_salary ? money(r.min_salary) : "—"}</td>
                  <td className="num">{r.max_salary ? money(r.max_salary) : "—"}</td>
                  <td><ActiveBadge active={r.is_active} /></td>
                  <td className="actions">
                    <button className={`btn-toggle ${r.is_active ? "btn-toggle-off" : "btn-toggle-on"}`}
                      onClick={async () => { try { await api.patch(`/hr/job-titles/${r.id}`, { is_active: !r.is_active }); list.reload(); } catch (err) { setError((err as Error).message); } }}
                    >{r.is_active ? t("إيقاف") : t("تفعيل")}</button>{" "}
                    <button
                      className="btn-delete"
                     
                      onClick={async () => { try { await api.del(`/hr/job-titles/${r.id}`); list.reload(); } catch (err) { setError((err as Error).message); } }}
                    >
                      {t("حذف")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{t("لا توجد مسميات وظيفية بعد.")}</Empty>
        )}
      </div>
    </div>
  );
}

function GradesCard({ list, setError }: { list: CardList; setError: (e: string | null) => void }) {
  const { t } = useI18n();
  const [f, setF] = useState({ name: "", min: "", max: "" });
  const [busy, setBusy] = useState(false);
  const rows = (list.data as (HrGrade[] | null)) ?? [];
  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div style={{ padding: "10px 14px" }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>🪜 {t("الدرجات الوظيفية")}</h2>
      </div>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            await api.post("/hr/grades", { name: f.name.trim(), min_salary: f.min || null, max_salary: f.max || null });
            setF({ name: "", min: "", max: "" });
            list.reload();
          } catch (err) {
            setError((err as Error).message);
          } finally {
            setBusy(false);
          }
        }}
        style={{ padding: "0 14px 10px" }}
      >
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end" }}>
          <Field label={t("اسم الدرجة*")}>
            <input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required maxLength={100} />
          </Field>
          <Field label={t("حد أدنى للراتب")}>
            <input dir="ltr" inputMode="decimal" value={f.min} onChange={(e) => setF({ ...f, min: e.target.value.replace(/[^0-9.]/g, "") })} />
          </Field>
          <Field label={t("حد أقصى للراتب")}>
            <input dir="ltr" inputMode="decimal" value={f.max} onChange={(e) => setF({ ...f, max: e.target.value.replace(/[^0-9.]/g, "") })} />
          </Field>
          <button type="submit" className="btn btn-primary" disabled={busy || !f.name.trim()}>{"+ "}{t("إضافة")}</button>
        </div>
      </form>
      <div className="table-wrap">
        {rows.length > 0 ? (
          <table>
            <thead>
              <tr><th>{t("الاسم")}</th><th className="num">{t("حد أدنى")}</th><th className="num">{t("حد أقصى")}</th><th>{t("الحالة")}</th><th /></tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td>{r.name}</td>
                  <td className="num">{r.min_salary ? money(r.min_salary) : "—"}</td>
                  <td className="num">{r.max_salary ? money(r.max_salary) : "—"}</td>
                  <td><ActiveBadge active={r.is_active} /></td>
                  <td className="actions">
                    <button className={`btn-toggle ${r.is_active ? "btn-toggle-off" : "btn-toggle-on"}`}
                      onClick={async () => { try { await api.patch(`/hr/grades/${r.id}`, { is_active: !r.is_active }); list.reload(); } catch (err) { setError((err as Error).message); } }}
                    >{r.is_active ? t("إيقاف") : t("تفعيل")}</button>{" "}
                    <button
                      className="btn-delete"
                     
                      onClick={async () => { try { await api.del(`/hr/grades/${r.id}`); list.reload(); } catch (err) { setError((err as Error).message); } }}
                    >
                      {t("حذف")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{t("لا توجد درجات بعد.")}</Empty>
        )}
      </div>
    </div>
  );
}

/** أنواع الإجازات: رصيد سنوي، مدفوعة/لا، أيام ترحيل. */
function LeaveTypesCard({ setError }: { setError: (e: string | null) => void }) {
  const { t } = useI18n();
  const list = useFetch(() => api.get<HrLeaveType[]>("/hr/leave-types"), "hr-leave-types-admin");
  const [f, setF] = useState({ name: "", days: "", carry: "" });
  const [busy, setBusy] = useState(false);
  const rows = list.data ?? [];
  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div style={{ padding: "10px 14px" }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>🏖️ {t("أنواع الإجازات")}</h2>
      </div>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            await api.post("/hr/leave-types", { name: f.name.trim(), days_per_year: f.days || "0", carry_over_days: f.carry || "0" });
            setF({ name: "", days: "", carry: "" });
            list.reload();
          } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
        }}
        style={{ padding: "0 14px 10px" }}
      >
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end" }}>
          <Field label={t("اسم النوع*")}>
            <input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required maxLength={100} />
          </Field>
          <Field label={t("أيام/سنة")}>
            <input dir="ltr" inputMode="decimal" value={f.days} onChange={(e) => setF({ ...f, days: e.target.value.replace(/[^0-9.]/g, "") })} />
          </Field>
          <Field label={t("أيام ترحيل")}>
            <input dir="ltr" inputMode="decimal" value={f.carry} onChange={(e) => setF({ ...f, carry: e.target.value.replace(/[^0-9.]/g, "") })} />
          </Field>
          <button type="submit" className="btn btn-primary" disabled={busy || !f.name.trim()}>{t("+ إضافة")}</button>
        </div>
      </form>
      <div className="table-wrap">
        {rows.length > 0 ? (
          <table>
            <thead>
              <tr><th>{t("الاسم")}</th><th className="num">{t("أيام/سنة")}</th><th className="num">{t("ترحيل")}</th><th>{t("الحالة")}</th><th /></tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td>{r.name}</td>
                  <td className="num">{r.days_per_year}</td>
                  <td className="num">{r.carry_over_days}</td>
                  <td><ActiveBadge active={r.is_active} /></td>
                  <td className="actions">
                    <button className={`btn-toggle ${r.is_active ? "btn-toggle-off" : "btn-toggle-on"}`}
                      onClick={async () => { try { await api.patch(`/hr/leave-types/${r.id}`, { is_active: !r.is_active }); list.reload(); } catch (err) { setError((err as Error).message); } }}
                    >{r.is_active ? t("إيقاف") : t("تفعيل")}</button>{" "}
                    <button
                      className="btn-delete"
                     
                      onClick={async () => { try { await api.del(`/hr/leave-types/${r.id}`); list.reload(); } catch (err) { setError((err as Error).message); } }}
                    >
                      {t("حذف")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{t("لا توجد أنواع إجازات — أضف «سنوية», «مرضية»…")}</Empty>
        )}
      </div>
    </div>
  );
}

/** الورديات: أوقات الدخول/الخروج ودقائق السماح وعبور منتصف الليل. */
function ShiftsCard({ setError }: { setError: (e: string | null) => void }) {
  const { t } = useI18n();
  const list = useFetch(() => api.get<HrShift[]>("/hr/shifts"), "hr-shifts");
  const [f, setF] = useState({ name: "", start: "09:00", end: "17:00", grace: "15", cross: false });
  const [busy, setBusy] = useState(false);
  const rows = list.data ?? [];
  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div style={{ padding: "10px 14px" }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>⏰ {t("الورديات")}</h2>
      </div>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            await api.post("/hr/shifts", { name: f.name.trim(), start_time: f.start, end_time: f.end, grace_minutes: Number(f.grace || "15"), cross_midnight: f.cross });
            setF({ name: "", start: "09:00", end: "17:00", grace: "15", cross: false });
            list.reload();
          } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
        }}
        style={{ padding: "0 14px 10px" }}
      >
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end" }}>
          <Field label={t("اسم الوردية*")}>
            <input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required maxLength={100} />
          </Field>
          <Field label={t("الدخول (HH:MM)")}>
            <input dir="ltr" pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$" value={f.start} onChange={(e) => setF({ ...f, start: e.target.value })} required />
          </Field>
          <Field label={t("الخروج (HH:MM)")}>
            <input dir="ltr" pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$" value={f.end} onChange={(e) => setF({ ...f, end: e.target.value })} required />
          </Field>
          <Field label={t("سماح (دقائق)")}>
            <input dir="ltr" inputMode="numeric" value={f.grace} onChange={(e) => setF({ ...f, grace: e.target.value.replace(/[^0-9]/g, "") })} />
          </Field>
          <label className="check"><input type="checkbox" checked={f.cross} onChange={(e) => setF({ ...f, cross: e.target.checked })} /> {t("عبور منتصف الليل")}</label>
          <button type="submit" className="btn btn-primary" disabled={busy || !f.name.trim()}>{t("+ إضافة")}</button>
        </div>
      </form>
      <div className="table-wrap">
        {rows.length > 0 ? (
          <table>
            <thead>
              <tr><th>{t("الاسم")}</th><th>{t("الدخول")}</th><th>{t("الخروج")}</th><th className="num">{t("سماح")}</th><th>{t("ليلية؟")}</th><th>{t("الحالة")}</th><th /></tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td>{r.name}</td>
                  <td dir="ltr">{r.start_time}</td>
                  <td dir="ltr">{r.end_time}</td>
                  <td className="num">{r.grace_minutes}</td>
                  <td>{r.cross_midnight ? t("نعم") : "—"}</td>
                  <td><ActiveBadge active={r.is_active} /></td>
                  <td className="actions">
                    <button className={`btn-toggle ${r.is_active ? "btn-toggle-off" : "btn-toggle-on"}`}
                      onClick={async () => { try { await api.patch(`/hr/shifts/${r.id}`, { is_active: !r.is_active }); list.reload(); } catch (err) { setError((err as Error).message); } }}
                    >{r.is_active ? t("إيقاف") : t("تفعيل")}</button>{" "}
                    <button
                      className="btn-delete"
                     
                      onClick={async () => { try { await api.del(`/hr/shifts/${r.id}`); list.reload(); } catch (err) { setError((err as Error).message); } }}
                    >
                      {t("حذف")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{t("لا توجد ورديات — أضف وردية صباحية كالبداية.")}</Empty>
        )}
      </div>
    </div>
  );
}

/** إسناد الورديات للموظفين: صف لكل موظف نشط مع قائمة اختيار الوردية. */
function ShiftAssignmentsCard({ setError }: { setError: (e: string | null) => void }) {
  const { t } = useI18n();
  const list = useFetch(() => api.get<HrShiftAssignment[]>("/hr/shift-assignments"), "hr-shift-assigned");
  const shifts = useFetch(() => api.get<HrShift[]>("/hr/shifts?active_only=true"), "hr-shifts-active");
  const employees = useFetch(() => api.get<HrEmployee[]>("/hr/employees?limit=200"), "hr-employees-assignments");
  const saving = useState(false);
  const setBusy = saving[1];
  const byEmployee = new Map((list.data ?? []).map((a) => [a.employee_id, a]));
  const rows = (employees.data ?? []).filter((e) => e.is_active);
  const assign = async (employeeId: number, shiftId: string) => {
    setBusy(true);
    try {
      await api.post("/hr/shift-assignments", { employee_id: employeeId, shift_id: shiftId === "" ? null : Number(shiftId) });
      list.reload();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };
  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div style={{ padding: "10px 14px", borderBottom: "1px solid var(--border, #e2e8f0)" }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>👷 {t("إسناد الورديات")}</h2>
        <span className="muted" style={{ fontSize: 13 }}>{t("اختر وردية لكل موظف — يُحسب التأخير تلقائيًا في سجل الحضور")}</span>
      </div>
      <div className="table-wrap" style={{ maxHeight: 360, overflow: "auto" }}>
        {rows.length > 0 ? (
          <table>
            <thead>
              <tr><th>{t("الموظف")}</th><th>{t("الوردية الحالية")}</th></tr>
            </thead>
            <tbody>
              {rows.map((e) => {
                const cur = byEmployee.get(e.id);
                return (
                  <tr key={e.id}>
                    <td>{e.full_name} <span className="muted">({e.code})</span></td>
                    <td>
                      <select value={cur ? String(cur.shift_id) : ""} onChange={(ev) => void assign(e.id, ev.target.value)} disabled={saving[0]}>
                        <option value="">{t("بدون وردية")}</option>
                        {(shifts.data ?? []).map((s) => (<option key={s.id} value={s.id}>{s.name} ({s.start_time}–{s.end_time})</option>))}
                      </select>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : (
          <Empty>{t("لا يوجد موظفون نشطون بعد.")}</Empty>
        )}
      </div>
    </div>
  );
}

/** العطلات الرسمية: فريدة بالتاريخ لكل شركة. */
function HolidaysCard({ setError }: { setError: (e: string | null) => void }) {
  const { t } = useI18n();
  const list = useFetch(() => api.get<HrHoliday[]>(`/hr/holidays?year=${new Date().getFullYear()}`), "hr-holidays");
  const [f, setF] = useState({ name: "", date: "" });
  const [busy, setBusy] = useState(false);
  const rows = list.data ?? [];
  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div style={{ padding: "10px 14px" }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>🎉 {t("العطلات الرسمية")}</h2>
      </div>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            await api.post("/hr/holidays", { name: f.name.trim(), holiday_date: f.date });
            setF({ name: "", date: "" });
            list.reload();
          } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
        }}
        style={{ padding: "0 14px 10px" }}
      >
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end" }}>
          <Field label={t("اسم العطلة*")}>
            <input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required maxLength={150} />
          </Field>
          <Field label={t("التاريخ*")}>
            <input type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} required />
          </Field>
          <button type="submit" className="btn btn-primary" disabled={busy || !f.name.trim() || !f.date}>{t("+ إضافة")}</button>
        </div>
      </form>
      <div className="table-wrap">
        {rows.length > 0 ? (
          <table>
            <thead>
              <tr><th>{t("التاريخ")}</th><th>{t("الاسم")}</th><th /></tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td>{r.holiday_date}</td>
                  <td>{r.name}</td>
                  <td className="actions">
                    <button
                      className="btn-delete"
                     
                      onClick={async () => { try { await api.del(`/hr/holidays/${r.id}`); list.reload(); } catch (err) { setError((err as Error).message); } }}
                    >
                      {t("حذف")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{t("لا توجد عطلات رسمية مسجلة لهذه السنة.")}</Empty>
        )}
      </div>
    </div>
  );
}
