/** HR — الخدمة الذاتية للموظف (ESS) + مطالبات التصحيح الذاتية
 *  (مقسّم من HR.tsx الأحادي — تدقيق 2026-11-18). */
import { useState, type FormEvent } from "react";
import { api } from "../../api";
import { money } from "../../format";
import { useFetch, type Fetched } from "../../hooks";
import { useI18n } from "../../i18n";
import type {
  HrAttendance,
  HrAttendanceCorrection,
  HrLeaveBalance,
  HrLeaveRequest,
  HrLeaveType,
  HrMePayslip,
  HrMeProfile,
} from "../../types";
import { Alert, Empty, Field, Loading, PageHeader } from "../../ui";
import { ATT_STATUS, MONTH_NAMES } from "./shared";

const CORR_STATUS: Record<HrAttendanceCorrection["status"], string> = {
  pending: "معلّق",
  approved: "معتمد",
  rejected: "مرفوض",
};

/** بطاقة الطلبات الذاتية: إنشاء إجازة + مطالبة تصحيح + متابعة الحالة. */
function SelfServiceRequestsCard({
  setError, types,
}: {
  setError: (e: string | null) => void;
  types: Fetched<HrLeaveType[]>;
}) {
  const { t } = useI18n();
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [f, setF] = useState({ type_id: "", from: "", to: "", reason: "" });
  const [corr, setCorr] = useState({ date: "", in: "", out: "", reason: "" });
  const corrections = useFetch(() => api.get<HrAttendanceCorrection[]>("/hr/me/attendance-corrections"), "me-corr");
  const requests = useFetch(() => api.get<HrLeaveRequest[]>("/hr/me/leave-requests"), "me-req");

  const submitLeave = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.post("/hr/me/leave-requests", {
        leave_type_id: Number(f.type_id),
        from_date: f.from,
        to_date: f.to,
        reason: f.reason.trim() || null,
      });
      setF({ type_id: "", from: "", to: "", reason: "" });
      setNote(t("أُرسل طلب الإجازة بانتظار موافقة المدير."));
      requests.reload();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  const submitCorrection = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.post("/hr/me/attendance-corrections", {
        work_date: corr.date,
        requested_check_in: corr.in || null,
        requested_check_out: corr.out || null,
        reason: corr.reason.trim(),
      });
      setCorr({ date: "", in: "", out: "", reason: "" });
      setNote(t("أُرسل طلب تصحيح الحضور بانتظار الاعتماد."));
      corrections.reload();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div style={{ padding: "10px 14px", borderBottom: "1px solid var(--border, #e2e8f0)" }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>📨 {t("طلباتي الذاتية")}</h2>
      </div>
      <div style={{ padding: "10px 14px" }}>
        {note && <Alert kind="info">{note}</Alert>}
        <form onSubmit={submitLeave} style={{ marginBottom: 8 }}>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end" }}>
          <Field label={t("نوع الإجازة*")}>
            <select value={f.type_id} onChange={(e) => setF({ ...f, type_id: e.target.value })} required>
              <option value="">—</option>
              {(types.data ?? []).map((tp) => (
                <option key={tp.id} value={tp.id}>{tp.name} ({tp.days_per_year} {t("يوم/سنة")})</option>
              ))}
            </select>
          </Field>
          <Field label={t("من*")}>
            <input type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} required />
          </Field>
          <Field label={t("إلى*")}>
            <input type="date" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} required />
          </Field>
          <Field label={t("السبب")}>
            <input value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />
          </Field>
          <button type="submit" className="btn btn-primary" disabled={busy || !f.type_id || !f.from || !f.to}>{t("+ طلب إجازة")}</button>
        </div>
      </form>
      <form onSubmit={submitCorrection} style={{ marginBottom: 14 }}>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end" }}>
          <Field label={t("تصحيح حضور: اليوم*")}>
            <input type="date" value={corr.date} onChange={(e) => setCorr({ ...corr, date: e.target.value })} required />
          </Field>
          <Field label={t("دخول")}>
            <input dir="ltr" pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$" value={corr.in} onChange={(e) => setCorr({ ...corr, in: e.target.value })} placeholder="09:00" />
          </Field>
          <Field label={t("خروج")}>
            <input dir="ltr" pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$" value={corr.out} onChange={(e) => setCorr({ ...corr, out: e.target.value })} placeholder="17:00" />
          </Field>
          <Field label={t("السبب (5+ حرف)*")}>
            <input value={corr.reason} onChange={(e) => setCorr({ ...corr, reason: e.target.value })} required minLength={5} />
          </Field>
          <button type="submit" className="btn" disabled={busy || !corr.date || (!corr.in && !corr.out)}>🔧 {t("طلب تصحيح")}</button>
        </div>
      </form>

        <div className="table-wrap">
          {((corrections.data ?? []).length > 0 || (requests.data ?? []).length > 0) ? (
            <table>
              <thead>
                <tr><th>{t("النوع")}</th><th>{t("الفترة/اليوم")}</th><th className="num">{t("الأيام")}</th><th>{t("الحالة")}</th><th>{t("السبب/القرار")}</th></tr>
              </thead>
              <tbody>
                {(requests.data ?? []).map((r) => (
                  <tr key={`L${r.id}`}>
                    <td>🏖 {r.leave_type_name}</td>
                    <td dir="ltr">{r.from_date} → {r.to_date}</td>
                    <td className="num">{r.days}</td>
                    <td><span className={`badge ${r.status === "approved" ? "badge-confirmed" : r.status === "pending" ? "badge-draft" : "badge-off"}`}>{t(r.status)}</span></td>
                    <td>{r.reason ?? r.decision_note ?? "—"}</td>
                  </tr>
                ))}
                {(corrections.data ?? []).map((c) => (
                  <tr key={`C${c.id}`}>
                    <td>🔧 {t("تصحيح حضور")}</td>
                    <td dir="ltr">{c.work_date} {c.requested_check_in ?? ""}{c.requested_check_out ? ` → ${c.requested_check_out}` : ""}</td>
                    <td className="num">—</td>
                    <td><span className={`badge ${c.status === "approved" ? "badge-confirmed" : c.status === "pending" ? "badge-draft" : "badge-off"}`}>{CORR_STATUS[c.status]}</span></td>
                    <td>{c.reason}{c.decision_note ? ` — ${c.decision_note}` : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty>{t("لا طلبات بعد — استخدم النماذج أعلاه.")}</Empty>
          )}
        </div>
      </div>
    </div>
  );
}

/** صفحة بوابة الموظف (ESS) — متاحة لكل مستخدم مرتبط بملف موظف. */
export function HrSelfService() {
  const { t } = useI18n();
  const year = new Date().getFullYear();
  const [callErr, setCallErr] = useState<string | null>(null);

  const profile = useFetch(() => api.get<HrMeProfile>("/hr/me").catch(() => {
    return Promise.reject(new Error("NOT_LINKED"));
  }), "ess-me");

  const balances = useFetch(() => api.get<HrLeaveBalance[]>("/hr/me/leave-balances"), "ess-bal");
  const mySlips = useFetch(() => api.get<HrMePayslip[]>("/hr/me/payslips"), "ess-slips");
  const myAttendance = useFetch(() => api.get<HrAttendance[]>(`/hr/me/attendance?year=${year}&limit=200`), `ess-att-${year}`);
  const types = useFetch(() => api.get<HrLeaveType[]>("/hr/leave-types?active_only=true"), "ess-types");

  const POStat = (c: HrAttendance["status"]) => (
    <span className={`badge ${c === "present" ? "badge-confirmed" : c === "late" ? "badge-draft" : "badge-off"}`}>{ATT_STATUS[c]}</span>
  );

  if (profile.error === "NOT_LINKED" || (profile.error ?? "").includes("غير مرتبط")) {
    return (
      <>
        <PageHeader title={t("خدمة الموظف — حسابي")} />
        <div className="card" style={{ padding: "24px", textAlign: "center" }}>
          <p style={{ fontSize: 16, marginBottom: 8 }}>🔒 {t("حسابك غير مرتبط بملف موظف")}</p>
          <p className="muted">{t("اطلب من إدارة الموارد البشرية ربط حسابك بملفك الوظيفي، وستظهر هنا أرصدتك وحضورك وطلباتك ذاتية.")}</p>
        </div>
      </>
    );
  }

  return (
    <>
      <PageHeader title={t("خدمة الموظف — حسابي")} />
      {callErr && <Alert>{callErr}</Alert>}

      <div className="card" style={{ marginBottom: 14, padding: "12px 16px" }}>
        {profile.loading ? (
          <Loading />
        ) : profile.data ? (
          <div style={{ display: "flex", gap: 18, flexWrap: "wrap", alignItems: "center" }}>
            <strong style={{ fontSize: 17 }}>{profile.data.full_name}</strong>
            <span className="muted" style={{ fontSize: 13 }}>({profile.data.code})</span>
            {profile.data.department_name && <span>🏢 {t("الإدارة")}: <strong>{profile.data.department_name}</strong></span>}
            {profile.data.job_title_name && <span>💼 {t("المسمى")}: <strong>{profile.data.job_title_name}</strong></span>}
            {profile.data.manager_name && <span>👤 {t("المدير")}: <strong>{profile.data.manager_name}</strong></span>}
            <span style={{ marginInlineStart: "auto" }} dir="ltr"><em>{profile.data.hire_date}</em></span>
          </div>
        ) : null}
      </div>

      <div className="card" style={{ marginBottom: 14 }}>
        <div style={{ padding: "10px 14px", borderBottom: "1px solid var(--border, #e2e8f0)" }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>🏖 {t("أرصدة إجازاتي")}</h2>
        </div>
        <div className="table-wrap">
          {(balances.data ?? []).length > 0 ? (
            <table>
              <thead>
                <tr><th>{t("النوع")}</th><th className="num">{t("المستحق")}</th><th className="num">{t("المستخدم")}</th><th className="num">{t("المتبقي")}</th></tr>
              </thead>
              <tbody>
                {(balances.data ?? []).map((b) => (
                  <tr key={b.id}>
                    <td>{b.leave_type_name}</td>
                    <td className="num">{b.entitled_days}</td>
                    <td className="num" style={{ color: b.used_days !== "0.0" ? "var(--danger)" : undefined }}>{b.used_days}</td>
                    <td className="num" style={{ fontWeight: 700 }}>{b.remaining_days}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty>{t("لا أرصدة بعد.")}</Empty>
          )}
        </div>
      </div>

      <SelfServiceRequestsCard setError={setCallErr} types={types} />

      <div className="card" style={{ marginBottom: 14 }}>
        <div style={{ padding: "10px 14px", borderBottom: "1px solid var(--border, #e2e8f0)" }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>⏱ {t(`حضوري — سنة ${year}`)}</h2>
        </div>
        <div className="table-wrap" style={{ maxHeight: 320, overflow: "auto" }}>
          {(myAttendance.data ?? []).length > 0 ? (
            <table>
              <thead>
                <tr><th>{t("اليوم")}</th><th>{t("الدخول")}</th><th>{t("الخروج")}</th><th className="num">{t("تأخير")}</th><th className="num">{t("إضافي")}</th><th>{t("الحالة")}</th></tr>
              </thead>
              <tbody>
                {(myAttendance.data ?? []).map((a) => (
                  <tr key={a.id}>
                    <td>{a.work_date}</td>
                    <td dir="ltr">{a.check_in ?? "—"}</td>
                    <td dir="ltr">{a.check_out ?? "—"}</td>
                    <td className="num">{a.late_minutes || "—"}</td>
                    <td className="num">{a.overtime_minutes || "—"}</td>
                    <td>{POStat(a.status)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty>{t("لا سجلات حضور لهذه السنة.")}</Empty>
          )}
        </div>
      </div>

      <div className="card" style={{ marginBottom: 14 }}>
        <div style={{ padding: "10px 14px", borderBottom: "1px solid var(--border, #e2e8f0)" }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>💰 {t("قسائم رواتبي (المُرحّلة)")}</h2>
        </div>
        <div className="table-wrap">
          {(mySlips.data ?? []).length > 0 ? (
            <table>
              <thead>
                <tr><th>{t("الفترة")}</th><th className="num">{t("الأساسي")}</th><th className="num">{t("استحقاقات")}</th><th className="num">{t("خصومات")}</th><th className="num">{t("الصافي")}</th><th>{t("الحالة")}</th></tr>
              </thead>
              <tbody>
                {(mySlips.data ?? []).map((s) => (
                  <tr key={s.id}>
                    <td dir="ltr">{MONTH_NAMES[s.month - 1]} {s.year}</td>
                    <td className="num">{money(s.base_salary)}</td>
                    <td className="num">{s.total_earnings !== "0.00" ? money(s.total_earnings) : "—"}</td>
                    <td className="num" style={{ color: s.total_deductions !== "0.00" ? "var(--danger)" : undefined }}>{s.total_deductions !== "0.00" ? money(s.total_deductions) : "—"}</td>
                    <td className="num" style={{ fontWeight: 700 }}>{money(s.net_pay)}</td>
                    <td><span className={`badge ${s.run_status === "posted" ? "badge-confirmed" : "badge-draft"}`}>{s.run_status === "posted" ? t("مُرحَّل") : t("مسودّة")}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty>{t("لا قسائم بعد — تظهر بعد ترحيل أول مسير.")}</Empty>
          )}
        </div>
      </div>
    </>
  );
}
