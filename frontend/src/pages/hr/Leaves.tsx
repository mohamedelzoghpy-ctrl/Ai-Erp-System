/** HR — الإجازات: الأنواع تلقائيًا، الأرصدة، الطلبات مع موافقة/رفض/إلغاء
 *  (مقسّم من HR.tsx الأحادي — تدقيق 2026-11-18). */
import { useState, type FormEvent } from "react";
import { api } from "../../api";
import { useFetch, usePagedList } from "../../hooks";
import { useI18n } from "../../i18n";
import type { HrEmployee, HrLeaveBalance, HrLeaveRequest, HrLeaveType } from "../../types";
import { Alert, Empty, Field, Loading, Lookup, Modal, PageHeader, Pager } from "../../ui";

const LEAVE_STATUS: Record<HrLeaveRequest["status"], string> = {
  pending: "معلّق",
  approved: "معتمد",
  rejected: "مرفوض",
  cancelled: "ملغى",
};

export function HrLeaves() {
  const { t } = useI18n();
  const today = new Date().toISOString().slice(0, 10);
  const year = today.slice(0, 4);
  const balances = useFetch(() => api.get<HrLeaveBalance[]>(`/hr/leave-balances?year=${year}`), `hr-balances-${year}`);
  const types = useFetch(() => api.get<HrLeaveType[]>("/hr/leave-types?active_only=true"), "hr-leave-types");
  const [statusF, setStatusF] = useState<string>("pending");
  const requests = usePagedList<HrLeaveRequest>("/hr/leave-requests", { request_status: statusF || undefined });

  const [openAdd, setOpenAdd] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [f, setF] = useState({ employee: null as HrEmployee | null, type_id: "", from_date: today, to_date: today, reason: "" });
  const [decision, setDecision] = useState<{ req: HrLeaveRequest; kind: "approve" | "reject" } | null>(null);
  const [decisionNote, setDecisionNote] = useState("");

  const submitAdd = async (e: FormEvent) => {
    e.preventDefault();
    if (!f.employee || !f.type_id) return;
    setBusy(true);
    setError(null);
    try {
      await api.post("/hr/leave-requests", {
        employee_id: f.employee.id,
        leave_type_id: Number(f.type_id),
        from_date: f.from_date,
        to_date: f.to_date,
        reason: f.reason.trim() || null,
      });
      setOpenAdd(false);
      setF({ employee: null, type_id: "", from_date: today, to_date: today, reason: "" });
      setNote(t("تم إنشاء طلب الإجازة في حالة «معلّق»."));
      requests.reload();
      balances.reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const decide = async () => {
    if (!decision) return;
    setBusy(true);
    setError(null);
    try {
      if (decision.kind === "approve") {
        await api.post(`/hr/leave-requests/${decision.req.id}/approve`, { decision_note: decisionNote.trim() || null });
        setNote(t("تمت الموافقة وخصم الأيام من الرصيد."));
      } else {
        await api.post(`/hr/leave-requests/${decision.req.id}/reject`, { decision_note: decisionNote.trim() || null });
        setNote(t("تم رفض الطلب."));
      }
      setDecision(null);
      setDecisionNote("");
      requests.reload();
      balances.reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const leaveBadge = (s: HrLeaveRequest["status"]) => (
    <span className={`badge ${s === "approved" ? "badge-confirmed" : s === "pending" ? "badge-draft" : "badge-off"}`}>{LEAVE_STATUS[s]}</span>
  );

  return (
    <>
      <PageHeader title={t("الإجازات")}>
        <button className="btn btn-primary" onClick={() => { setError(null); setOpenAdd(true); }}>
          {"+ "}{t("طلب إجازة")}
        </button>
      </PageHeader>

      <Alert>{error}</Alert>
      {note && (
        <div style={{ marginBottom: 10, padding: "8px 12px", borderRadius: 8, fontSize: 13, background: "var(--ok-bg)", color: "var(--ok)" }}>
          {note}
        </div>
      )}

      <div className="card" style={{ marginBottom: 14 }}>
        <div style={{ padding: "10px 14px", borderBottom: "1px solid var(--border, #e2e8f0)" }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>⚖️ {t(`أرصدة الإجازات — سنة ${year}`)}</h2>
        </div>
        <div className="table-wrap">
          {balances.loading ? (
            <Loading />
          ) : (balances.data ?? []).length > 0 ? (
            <table>
              <thead>
                <tr>
                  <th>{t("الموظف")}</th>
                  <th>{t("النوع")}</th>
                  <th className="num">{t("المستحق")}</th>
                  <th className="num">{t("المُرحَّل")}</th>
                  <th className="num">{t("المستخدم")}</th>
                  <th className="num">{t("المتبقي")}</th>
                </tr>
              </thead>
              <tbody>
                {(balances.data ?? []).map((b) => (
                  <tr key={b.id}>
                    <td>{b.employee_name} <span className="muted">({b.employee_code})</span></td>
                    <td>{b.leave_type_name}</td>
                    <td className="num">{b.entitled_days}</td>
                    <td className="num">{b.carried_days}</td>
                    <td className="num">{b.used_days}</td>
                    <td className="num" style={{ fontWeight: 700, color: b.remaining_days === "0.0" ? "var(--danger)" : undefined }}>{b.remaining_days}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty>{t("لا يوجد موظفون نشطون أو أنواع إجازات مفعّلة بعد.")}</Empty>
          )}
        </div>
      </div>

      <div className="toolbar" style={{ display: "flex", gap: 8, marginBottom: 14 }}>
        <select value={statusF} onChange={(e) => setStatusF(e.target.value)}>
          <option value="">{t("كل الحالات")}</option>
          {Object.entries(LEAVE_STATUS).map(([k, v]) => (<option key={k} value={k}>{v}</option>))}
        </select>
      </div>

      <div className="card table-wrap">
        {requests.loading && !requests.data ? (
          <Loading />
        ) : (requests.data ?? []).length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>{t("الموظف")}</th>
                <th>{t("النوع")}</th>
                <th>{t("من")}</th>
                <th>{t("إلى")}</th>
                <th className="num">{t("الأيام")}</th>
                <th>{t("الحالة")}</th>
                <th>{t("السبب / القرار")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {(requests.data ?? []).map((r) => (
                <tr key={r.id}>
                  <td><strong>{r.employee_name}</strong> <span className="muted">({r.employee_code})</span></td>
                  <td>{r.leave_type_name}</td>
                  <td>{r.from_date}</td>
                  <td>{r.to_date}</td>
                  <td className="num">{r.days}</td>
                  <td>{leaveBadge(r.status)}</td>
                  <td>{r.reason ?? r.decision_note ?? "—"}</td>
                  <td className="actions">
                    {r.status === "pending" && (
                      <>
                        <button
                          className="btn btn-sm"
                          style={{ color: "#15803d", borderColor: "#15803d" }}
                          onClick={() => setDecision({ req: r, kind: "approve" })}
                        >
                          ✓ {t("موافقة")}
                        </button>{" "}
                        <button
                          className="btn btn-sm"
                          style={{ color: "var(--danger)", borderColor: "var(--danger)" }}
                          onClick={() => setDecision({ req: r, kind: "reject" })}
                        >
                          ✕ {t("رفض")}
                        </button>{" "}
                      </>
                    )}
                    {r.status === "approved" && (
                      <button
                        className="btn btn-sm"
                        onClick={() => { setError(null); setBusy(true); void (async () => { try { await api.post(`/hr/leave-requests/${r.id}/cancel`); setNote(t("تم إلغاء الإجازة وأعيدت أيامها للرصيد.")); requests.reload(); balances.reload(); } catch (err) { setError((err as Error).message); } finally { setBusy(false); } })(); }}
                        disabled={busy}
                      >
                        {t("إلغاء")}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{t("لا توجد طلبات إجازة مطابقة.")}</Empty>
        )}
      </div>
      <Pager list={requests} />

      {openAdd && (
        <Modal title={t("طلب إجازة جديد")} onClose={() => setOpenAdd(false)} wide>
          <form onSubmit={submitAdd}>
            <Alert>{error}</Alert>
            <div className="form-grid">
              <Field label="الموظف*">
                <Lookup<HrEmployee>
                  path="/hr/employees"
                  value={f.employee}
                  onChange={(v) => setF({ ...f, employee: v })}
                  label={(x) => `${x.full_name} (${x.code})`}
                  placeholder="ابحث بالاسم أو الكود…"
                />
              </Field>
              <Field label="نوع الإجازة*">
                <select value={f.type_id} onChange={(e) => setF({ ...f, type_id: e.target.value })} required>
                  <option value="">—</option>
                  {(types.data ?? []).map((x) => (<option key={x.id} value={x.id}>{x.name} ({x.days_per_year} يوم/سنة)</option>))}
                </select>
              </Field>
              <Field label="من تاريخ*">
                <input type="date" value={f.from_date} onChange={(e) => setF({ ...f, from_date: e.target.value })} required />
              </Field>
              <Field label="إلى تاريخ*">
                <input type="date" value={f.to_date} onChange={(e) => setF({ ...f, to_date: e.target.value })} required />
              </Field>
              <Field label="السبب">
                <input value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />
              </Field>
            </div>
            <div className="form-actions" style={{ marginTop: 14 }}>
              <button type="submit" className="btn btn-primary" disabled={busy || !f.employee || !f.type_id}>{busy ? t("جارٍ الحفظ…") : t("إنشاء الطلب")}</button>
              <button type="button" className="btn" onClick={() => setOpenAdd(false)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}

      {decision && (
        <Modal title={decision.kind === "approve" ? t("موافقة على الطلب") : t("رفض الطلب")} onClose={() => setDecision(null)}>
          <p style={{ margin: "0 0 10px" }}>
            {decision.req.employee_name} · {decision.req.leave_type_name} · {decision.req.from_date} → {decision.req.to_date} ({decision.req.days} يوم)
          </p>
          <Field label={t("ملاحظة القرار (اختياري)")}>
            <input value={decisionNote} onChange={(e) => setDecisionNote(e.target.value)} />
          </Field>
          <div className="form-actions" style={{ marginTop: 14 }}>
            <button
              className="btn btn-primary"
              disabled={busy}
              style={decision.kind === "reject" ? { background: "var(--danger)", borderColor: "var(--danger)" } : undefined}
              onClick={() => void decide()}
            >
              {busy ? t("جارٍ التنفيذ…") : decision.kind === "approve" ? `✓ ${t("تأكيد الموافقة")}` : `✕ ${t("تأكيد الرفض")}`}
            </button>
            <button type="button" className="btn" onClick={() => setDecision(null)}>{t("إلغاء")}</button>
          </div>
        </Modal>
      )}
    </>
  );
}
