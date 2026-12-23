/** HR — المواهب (S6): لوحة تحليلية + توظيف ATS + أداء + تدريب
 *  (مقسّم من HR.tsx الأحادي — تدقيق 2026-11-18). */
import { useState, type FormEvent } from "react";
import { api } from "../../api";
import { money } from "../../format";
import { useFetch, usePagedList } from "../../hooks";
import { useI18n } from "../../i18n";
import type {
  Department,
  HrAnalytics,
  HrApplicant,
  ApplicantStage,
  HrEmployee,
  HrEnrollment,
  HrJobPosting,
  HrReview,
  HrReviewCycle,
  HrTraining,
} from "../../types";
import { Alert, Empty, Field, Loading, Lookup, Modal, PageHeader, Pager } from "../../ui";

const STAGE_LITERAL: Record<ApplicantStage, string> = {
  applied: "تقدم بطلب",
  screening: "فرز",
  interview: "مقابلة",
  offer: "عرض عمل",
  hired: "تم التعيين",
  rejected: "مرفوض",
};

const POSTING_STATUS: Record<HrJobPosting["status"], string> = {
  open: "مفتوح",
  on_hold: "معلّق",
  closed: "مغلق",
  filled: "اكتمل",
};

const EMP_TYPE: Record<string, string> = {
  full_time: "دوام كامل",
  part_time: "دوام جزئي",
  contract: "عقد مؤقت",
  internship: "تدريب مهني",
};

const ENROLL_STATUS: Record<HrEnrollment["status"], string> = {
  enrolled: "مسجَّل",
  completed: "أتمّ الدورة",
  no_show: "لم يحضر",
};

/** بطاقة KPI صغيرة للوحة التحليلية. */
function Kpi({ title, value, hint, tone }: { title: string; value: string; hint?: string; tone?: "good" | "warn" | "off" }) {
  const color = tone === "good" ? "#15803d" : tone === "warn" ? "#b45309" : tone === "off" ? "var(--danger)" : undefined;
  return (
    <div className="card" style={{ padding: "10px 14px", marginInlineEnd: 10, marginBottom: 10, flex: "1 1 150px" }}>
      <div className="muted" style={{ fontSize: 12 }}>{title}</div>
      <div style={{ fontSize: 20, fontWeight: 700, color }} dir="ltr">{value}</div>
      {hint && <div className="muted" style={{ fontSize: 11 }}>{hint}</div>}
    </div>
  );
}

/** لوحة HR التحليلية — أعلى صفحة التوظيف والمواهب. */
function AnalyticsStrip({ refreshKey }: { refreshKey: number }) {
  const { t } = useI18n();
  const list = useFetch(() => api.get<HrAnalytics>("/hr/analytics"), `hr-analytics-${refreshKey}`);
  if (list.error) return <Alert>{list.error}</Alert>;
  if (list.loading) return <Loading />;
  const d = list.data;
  if (!d) return null;
  const stages = d.recruiting.applicants_by_stage;
  return (
    <div style={{ marginBottom: 14 }}>
      <div className="card" style={{ padding: "10px 14px", marginBottom: 10 }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>📊 {t("لوحة HR التحليلية")}</h2>
      </div>
      <div style={{ display: "flex", flexWrap: "wrap" }}>
        <Kpi title={t("نسبة الحضور (الشهر)")} value={`${d.attendance.attendance_rate}%`} tone={d.attendance.attendance_rate >= 90 ? "good" : d.attendance.attendance_rate >= 70 ? "warn" : "off"} hint={`${d.attendance.records} ${t("سجل")}`} />
        <Kpi title={t("متأخرات الشهر")} value={String(d.attendance.late)} hint={`${d.attendance.absent} ${t("غياب")}`} />
        <Kpi title={t("قيد الموافقة")} value={String(d.leaves.pending_requests)} hint={`${d.leaves.approved_days_this_year} ${t("يوم معتمد هذا العام")}`} />
        <Kpi title={t("دوران العمالة")} value={`${d.turnover.rate}%`} tone={d.turnover.rate > 15 ? "off" : "good"} hint={`${d.turnover.terminated} / ${d.turnover.headcount}`} />
        <Kpi title={t("صافي آخر مسير")} value={d.payroll.last_run_period ?? "—"} hint={`${d.payroll.slips} ${t("قسيمة")} · ${money(d.payroll.net_total)}`} />
        <Kpi title={t("سلف نشطة (متبقٍ)")} value={String(d.payroll.advances_active)} hint={money(d.payroll.advances_outstanding)} />
        <Kpi title={t("إعلانات مفتوحة")} value={String(d.recruiting.open_postings)} hint={Object.entries(stages).map(([s, c]) => `${STAGE_LITERAL[s as ApplicantStage] ?? s}: ${c}`).join(" · ") || "—"} />
        <Kpi title={t("متوسط الأداء")} value={d.talent.avg_score != null ? `${d.talent.avg_score}/5` : "—"} tone={d.talent.avg_score != null && d.talent.avg_score >= 4 ? "good" : undefined} hint={`${d.talent.trainings} ${t("دورة تدريب")}`} />
      </div>
    </div>
  );
}

/** بطاقة التوظيف: إعلانات + متقدمون بتدرج المراحل + تعيين. */
function RecruitingCard({ setError }: { setError: (e: string | null) => void }) {
  const { t } = useI18n();
  const postings = usePagedList<HrJobPosting>("/hr/job-postings", { posting_status: "" });
  const [postingFilter, setPostingFilter] = useState<string>("");
  const applicants = usePagedList<HrApplicant>("/hr/applicants", { posting_id: postingFilter || null });
  const [openPosting, setOpenPosting] = useState(false);
  const [openApplicant, setOpenApplicant] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const [pf, setPf] = useState({ title: "", openings: "1", dept: "", desc: "" });
  const [af, setAf] = useState({ posting: "", name: "", email: "", phone: "", source: "" });

  const departments = useFetch(() => api.get<Department[]>("/company/departments"), "hr6-depts");
  const [busy, setBusy] = useState(false);

  const submitPosting = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      await api.post("/hr/job-postings", {
        title: pf.title.trim(),
        openings: Number(pf.openings) || 1,
        department_id: pf.dept ? Number(pf.dept) : null,
        description: pf.desc.trim() || null,
      });
      setPf({ title: "", openings: "1", dept: "", desc: "" });
      setOpenPosting(false);
      setNote(t("أُنشئ إعلان التوظيف."));
      postings.reload();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  const submitApplicant = async (e: FormEvent) => {
    e.preventDefault();
    const pid = Number(af.posting.split("|")[0]);
    setBusy(true); setError(null);
    try {
      await api.post(`/hr/job-postings/${pid}/applicants`, {
        full_name: af.name.trim(), email: af.email.trim(), phone: af.phone.trim() || null, source: af.source.trim() || null,
      });
      setAf({ posting: "", name: "", email: "", phone: "", source: "" });
      setOpenApplicant(false);
      setNote(t("سُجّل المتقدم في مرحلة «تقدم بطلب»."));
      applicants.reload();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  const act = async (fn: () => Promise<unknown>, msg: string) => {
    setBusy(true); setError(null);
    try { await fn(); setNote(msg); applicants.reload(); postings.reload(); } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div style={{ padding: "10px 14px", borderBottom: "1px solid var(--border, #e2e8f0)", display: "flex", alignItems: "center", gap: 10 }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>🧲 {t("التوظيف (ATS)")}</h2>
        <button className="btn btn-sm btn-primary" style={{ marginInlineStart: "auto" }} onClick={() => setOpenPosting(true)}>{t("+ إعلان وظيفة")}</button>
        <button className="btn btn-sm" onClick={() => setOpenApplicant(true)}>{t("+ تسجيل متقدم")}</button>
      </div>
      {note && <Alert kind="info">{note}</Alert>}
      <div className="table-wrap">
        {postings.data && postings.data.length > 0 ? (
          <table>
            <thead>
              <tr><th>{t("الكود")}</th><th>{t("الوظيفة")}</th><th>{t("الإدارة")}</th><th className="num">{t("المناصب")}</th><th>{t("النوع")}</th><th>{t("الحالة")}</th><th>{t("المعيّنان")}</th></tr>
            </thead>
            <tbody>
              {postings.data.map((p) => (
                <tr key={p.id}>
                  <td dir="ltr">{p.code}</td>
                  <td><strong>{p.title}</strong></td>
                  <td>{p.department_name ?? "—"}</td>
                  <td className="num">{p.openings}</td>
                  <td>{EMP_TYPE[p.employment_type] ?? p.employment_type}</td>
                  <td><span className={`badge ${p.status === "open" ? "badge-confirmed" : p.status === "filled" ? "badge-off" : "badge-draft"}`}>{POSTING_STATUS[p.status]}</span></td>
                  <td className="num">{p.hired_count}/{p.openings}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (<Empty>{t("لا إعلانات توظيف بعد.")}</Empty>)}
      </div>

      <div style={{ padding: "8px 14px", borderBottom: "1px solid var(--border, #e2e8f0)" }}>
        <select value={postingFilter} onChange={(e) => setPostingFilter(e.target.value)} style={{ maxWidth: 320 }}>
          <option value="">{t("كل المتقدمين (كل الإعلانات)")}</option>
          {(postings.data ?? []).map((p) => (
            <option key={p.id} value={p.id}>{p.code} — {p.title}</option>
          ))}
        </select>
      </div>
      <div className="table-wrap">
        {applicants.data && applicants.data.length > 0 ? (
          <table>
            <thead>
              <tr><th>{t("الاسم")}</th><th>{t("الإعلان")}</th><th dir="ltr">{t("البريد")}</th><th>{t("المرحلة")}</th><th>{t("المصدر")}</th><th /></tr>
            </thead>
            <tbody>
              {applicants.data.map((a) => (
                <tr key={a.id}>
                  <td><strong>{a.full_name}</strong></td>
                  <td className="muted" dir="ltr">{a.posting_code}</td>
                  <td dir="ltr">{a.email}</td>
                  <td>
                    <span className={`badge ${a.stage === "hired" ? "badge-confirmed" : a.stage === "rejected" ? "badge-off" : "badge-draft"}`}>{STAGE_LITERAL[a.stage]}</span>
                  </td>
                  <td>{a.source ?? "—"}</td>
                  <td className="actions">
                    {!["hired", "rejected"].includes(a.stage) && (
                      <>
                        <button className="btn btn-sm" disabled={busy} onClick={() => void act(() => api.post(`/hr/applicants/${a.id}/advance`, {}), t("تدرّج المتقدم للمرحلة التالية."))}>→ {t("تدرّج")}</button>{" "}
                        <button className="btn btn-sm" disabled={busy} style={{ color: "var(--danger)", borderColor: "var(--danger)" }} onClick={() => void act(() => api.post(`/hr/applicants/${a.id}/reject`, {}), t("رُفض المتقدم."))}>{t("رفض")}</button>
                      </>
                    )}
                    {a.stage === "offer" && (
                      <button className="btn btn-sm btn-primary" disabled={busy} onClick={() => void act(() => api.post(`/hr/applicants/${a.id}/hire`, {}), t("تم التعيين وإنشاء ملف الموظف."))}>✓ {t("تعيين")}</button>
                    )}
                    {a.stage === "hired" && a.hired_employee_id && (
                      <span className="muted">#{a.hired_employee_id}</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (<Empty>{t("لا متقدمين بعد.")}</Empty>)}
      </div>
      <Pager list={applicants} />

      {openPosting && (
        <Modal title={t("إعلان وظيفة جديد")} onClose={() => setOpenPosting(false)}>
          <form onSubmit={submitPosting}>
            {departments.error && (
              <Alert>{t("تعذر تحميل الإدارات")} — {departments.error}
                <button type="button" className="btn btn-sm" onClick={departments.reload}>{t("إعادة المحاولة")}</button>
              </Alert>
            )}
            <div className="form-grid">
              <Field label={t("المسمى*")}><input value={pf.title} onChange={(e) => setPf({ ...pf, title: e.target.value })} required minLength={3} /></Field>
              <Field label={t("عدد المناصب*")}><input type="number" min={1} max={100} value={pf.openings} onChange={(e) => setPf({ ...pf, openings: e.target.value })} required /></Field>
              <Field label={t("الإدارة")}>
                <select disabled={departments.loading || !!departments.error} value={pf.dept} onChange={(e) => setPf({ ...pf, dept: e.target.value })}>
                  <option value="">—</option>
                  {(departments.data ?? []).map((d) => (<option key={d.id} value={d.id}>{d.name}</option>))}
                </select>
              </Field>
              <Field label={t("الوصف")}><input value={pf.desc} onChange={(e) => setPf({ ...pf, desc: e.target.value })} /></Field>
            </div>
            <div className="actions" style={{ marginTop: 12 }}>
              <button type="submit" className="btn btn-primary" disabled={busy || !pf.title.trim()}>{t("إنشاء")}</button>
              <button type="button" className="btn" onClick={() => setOpenPosting(false)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}

      {openApplicant && (
        <Modal title={t("تسجيل متقدم جديد")} onClose={() => setOpenApplicant(false)}>
          <form onSubmit={submitApplicant}>
            <Alert>{null}</Alert>
            <div className="form-grid">
              <Field label={t("الإعلان*")}>
                <select value={af.posting} onChange={(e) => setAf({ ...af, posting: e.target.value })} required>
                  <option value="">—</option>
                  {(postings.data ?? []).filter((p) => p.status === "open").map((p) => (
                    <option key={p.id} value={`${p.id}|${p.title}`}>{p.code} — {p.title}</option>
                  ))}
                </select>
              </Field>
              <Field label={t("الاسم*")}><input value={af.name} onChange={(e) => setAf({ ...af, name: e.target.value })} required minLength={3} /></Field>
              <Field label={t("البريد الإلكتروني*")}><input type="email" dir="ltr" value={af.email} onChange={(e) => setAf({ ...af, email: e.target.value })} required /></Field>
              <Field label={t("الهاتف")}><input dir="ltr" value={af.phone} onChange={(e) => setAf({ ...af, phone: e.target.value })} /></Field>
              <Field label={t("المصدر")}><input value={af.source} onChange={(e) => setAf({ ...af, source: e.target.value })} placeholder="لينكدإن / ترشيح" /></Field>
            </div>
            <div className="actions" style={{ marginTop: 12 }}>
              <button type="submit" className="btn btn-primary" disabled={busy}>{t("تسجيل")}</button>
              <button type="button" className="btn" onClick={() => setOpenApplicant(false)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}

/** بطاقة الأداء: دورات + تقييمات. */
function PerformanceCard({ setError }: { setError: (e: string | null) => void }) {
  const { t } = useI18n();
  const cycles = useFetch(() => api.get<HrReviewCycle[]>("/hr/review-cycles"), "hr6-cycles");
  const [cycleId, setCycleId] = useState<string>("");
  const reviews = useFetch(() => (cycleId ? api.get<HrReview[]>(`/hr/review-cycles/${cycleId}/reviews`) : api.get<HrReview[]>("/hr/performance-reviews")), `hr6-reviews-${cycleId}`);
  const [busy, setBusy] = useState(false);
  const [rf, setRf] = useState({ cycle: "", employee: null as HrEmployee | null, q: "3", c: "3", tw: "3", i: "3", comment: "" });
  const [open, setOpen] = useState(false);

  const ReviewScore = ({ n }: { n: number }) => (
    <span className={`badge ${n >= 4 ? "badge-confirmed" : n >= 3 ? "badge-draft" : "badge-off"}`}>{n}/5</span>
  );

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!rf.employee || !rf.cycle) return;
    setBusy(true); setError(null);
    try {
      await api.post(`/hr/review-cycles/${rf.cycle}/reviews`, {
        employee_id: rf.employee.id, quality: Number(rf.q), commitment: Number(rf.c), teamwork: Number(rf.tw), initiative: Number(rf.i),
        comment: rf.comment.trim() || null,
      });
      setRf({ cycle: "", employee: null, q: "3", c: "3", tw: "3", i: "3", comment: "" });
      setOpen(false);
      reviews.reload(); cycles.reload();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div style={{ padding: "10px 14px", borderBottom: "1px solid var(--border, #e2e8f0)", display: "flex", alignItems: "center", gap: 10 }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>⭐ {t("تقييم الأداء")}</h2>
        <select value={cycleId} onChange={(e) => setCycleId(e.target.value)} className="btn btn-sm" style={{ maxWidth: 260 }}>
          <option value="">{t("كل الدورات")}</option>
          {(cycles.data ?? []).map((c) => (
            <option key={c.id} value={c.id}>{c.name} ({c.status === "open" ? t("مفتوحة") : t("مغلقة")})</option>
          ))}
        </select>
        <button className="btn btn-sm btn-primary" style={{ marginInlineStart: "auto" }} onClick={() => setOpen(true)}>{t("+ دورة تقييم")}</button>
      </div>
      {!!reviews.data?.length && <p className="muted">
        عدد التقييمات {reviews.data.length} · الموظفون المشمولون {new Set(reviews.data.map(r => r.employee_id)).size}
        {" · "}متوسط درجات التقييمات {(reviews.data.reduce((sum, r) => sum + Number(r.score), 0) / reviews.data.length).toFixed(2)}
      </p>}
      <div className="table-wrap">
        {(reviews.data ?? []).length > 0 ? (
          <table>
            <thead>
              <tr><th>{t("الموظف")}</th><th className="num">{t("الجودة")}</th><th className="num">{t("الالتزام")}</th><th className="num">{t("فريق العمل")}</th><th className="num">{t("المبادرة")}</th><th className="num">{t("المتوسط")}</th><th>{t("الملاحظة")}</th></tr>
            </thead>
            <tbody>
              {(reviews.data ?? []).map((r) => (
                <tr key={r.id}>
                  <td><strong>{r.employee_name}</strong> <span className="muted">({r.employee_code})</span></td>
                  <td className="num"><ReviewScore n={r.quality} /></td>
                  <td className="num"><ReviewScore n={r.commitment} /></td>
                  <td className="num"><ReviewScore n={r.teamwork} /></td>
                  <td className="num"><ReviewScore n={r.initiative} /></td>
                  <td className="num" style={{ fontWeight: 700 }} dir="ltr">{r.score}</td>
                  <td>{r.comment ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (<Empty>{t("لا تقييمات بعد — أنشئ دورة وسجّل تقييماً.")}</Empty>)}
      </div>

      {open && (
        <Modal title={t("دورة تقييم + تقييم موظف")} onClose={() => setOpen(false)} wide>
          <form onSubmit={submit}>
            <Alert>{null}</Alert>
            <div className="form-grid">
              <Field label={t("الدورة*")}>
                <select value={rf.cycle} onChange={(e) => setRf({ ...rf, cycle: e.target.value })} required>
                  <option value="">—</option>
                  {(cycles.data ?? []).filter((c) => c.status === "open").map((c) => (
                    <option key={c.id} value={c.id}>{c.name} ({c.period_start} → {c.period_end})</option>
                  ))}
                </select>
              </Field>
              <Field label={t("الموظف*")}>
                <Lookup<HrEmployee> path="/hr/employees" value={rf.employee} onChange={(v) => setRf({ ...rf, employee: v })} label={(x) => `${x.full_name} (${x.code})`} />
              </Field>
              {(["الجودة", "الالتزام", "فريق العمل", "المبادرة"] as const).map((lbl, idx) => (
                <Field key={lbl} label={`${lbl} (1-5)*`}>
                  <select value={[rf.q, rf.c, rf.tw, rf.i][idx]} onChange={(e) => {
                    const v = e.target.value;
                    setRf(idx === 0 ? { ...rf, q: v } : idx === 1 ? { ...rf, c: v } : idx === 2 ? { ...rf, tw: v } : { ...rf, i: v });
                  }}>
                    {[1, 2, 3, 4, 5].map((n) => (<option key={n} value={n}>{n}</option>))}
                  </select>
                </Field>
              ))}
              <Field label={t("ملاحظة")}><input value={rf.comment} onChange={(e) => setRf({ ...rf, comment: e.target.value })} /></Field>
            </div>
            <div className="actions" style={{ marginTop: 12 }}>
              <button type="submit" className="btn btn-primary" disabled={busy || !rf.cycle || !rf.employee}>{t("حفظ")}</button>
              <button type="button" className="btn" onClick={() => setOpen(false)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}

/** بطاقة التدريب: دورات + تسجيلات. */
function TrainingCard({ setError }: { setError: (e: string | null) => void }) {
  const { t } = useI18n();
  const trainings = useFetch(() => api.get<HrTraining[]>("/hr/trainings"), "hr6-trainings");
  const [selected, setSelected] = useState<number | null>(null);
  const enrollments = useFetch(() => (selected ? api.get<HrEnrollment[]>(`/hr/trainings/${selected}/enrollments`) : api.get<HrEnrollment[]>("/hr/enrollments")), `hr6-enroll-${selected}`);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const [tf, setTf] = useState({ title: "", provider: "", from: "", to: "", cost: "" });
  const [ef, setEf] = useState({ training: "", employee: null as HrEmployee | null });
  const [openEnroll, setOpenEnroll] = useState(false);

  const submitTraining = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      await api.post("/hr/trainings", {
        title: tf.title.trim(), provider: tf.provider.trim() || null,
        from_date: tf.from, to_date: tf.to, cost: tf.cost || "0",
      });
      setTf({ title: "", provider: "", from: "", to: "", cost: "" });
      setOpen(false);
      trainings.reload();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  const submitEnroll = async (e: FormEvent) => {
    e.preventDefault();
    if (!ef.employee || !ef.training) return;
    setBusy(true); setError(null);
    try {
      await api.post(`/hr/trainings/${ef.training}/enrollments`, { employee_id: ef.employee.id });
      setEf({ training: "", employee: null });
      setOpenEnroll(false);
      enrollments.reload(); trainings.reload();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true); setError(null);
    try { await fn(); enrollments.reload(); trainings.reload(); } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div style={{ padding: "10px 14px", borderBottom: "1px solid var(--border, #e2e8f0)", display: "flex", alignItems: "center", gap: 10 }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>🎓 {t("التدريب والتطوير")}</h2>
        <button className="btn btn-sm btn-primary" style={{ marginInlineStart: "auto" }} onClick={() => setOpen(true)}>{t("+ دورة تدريب")}</button>
        <button className="btn btn-sm" onClick={() => setOpenEnroll(true)}>{t("+ تسجيل موظف")}</button>
      </div>
      <div className="table-wrap">
        {(trainings.data ?? []).length > 0 ? (
          <table>
            <thead>
              <tr><th>{t("الكود")}</th><th>{t("الدورة")}</th><th>{t("المزوّد")}</th><th dir="ltr">{t("الفترة")}</th><th className="num">{t("التكلفة")}</th><th className="num">{t("المسجَّلون")}</th><th /></tr>
            </thead>
            <tbody>
              {(trainings.data ?? []).map((tr) => (
                <tr key={tr.id} style={selected === tr.id ? { background: "var(--hover-bg, rgba(0,0,0,0.03))" } : undefined}>
                  <td dir="ltr">{tr.code}</td>
                  <td>
                    <button className="btn-link" style={{ textDecoration: "underline" }} onClick={() => setSelected(selected === tr.id ? null : tr.id)}>
                      <strong>{tr.title}</strong>
                    </button>
                  </td>
                  <td>{tr.provider ?? "—"}</td>
                  <td dir="ltr">{tr.from_date} → {tr.to_date}</td>
                  <td className="num">{tr.cost !== "0.00" ? money(tr.cost) : "—"}</td>
                  <td className="num">{tr.enrollments_count}</td>
                  <td />
                </tr>
              ))}
            </tbody>
          </table>
        ) : (<Empty>{t("لا دورات تدريبية بعد.")}</Empty>)}
      </div>
      {selected != null && (
        <div className="table-wrap" style={{ borderTop: "1px solid var(--border, #e2e8f0)" }}>
          <table>
            <thead>
              <tr><th>{t("الموظف")}</th><th>{t("الحالة")}</th><th>{t("الشهادة")}</th><th /></tr>
            </thead>
            <tbody>
              {(enrollments.data ?? []).length > 0 ? (enrollments.data ?? []).map((en) => (
                <tr key={en.id}>
                  <td><strong>{en.employee_name}</strong> <span className="muted">({en.employee_code})</span></td>
                  <td><span className={`badge ${en.status === "completed" ? "badge-confirmed" : en.status === "no_show" ? "badge-off" : "badge-draft"}`}>{ENROLL_STATUS[en.status]}</span></td>
                  <td>{en.certificate_note ?? "—"}</td>
                  <td className="actions">
                    {en.status === "enrolled" && (
                      <>
                        <button className="btn btn-sm btn-primary" disabled={busy} onClick={() => void act(() => api.post(`/hr/enrollments/${en.id}/complete`, { certificate_note: null }))}>✓ {t("إتمام")}</button>{" "}
                        <button className="btn btn-sm" disabled={busy} onClick={() => void act(() => api.post(`/hr/enrollments/${en.id}/no-show`, {}))}>{t("لم يحضر")}</button>
                      </>
                    )}
                  </td>
                </tr>
              )) : (<tr><td colSpan={4}><Empty>{t("لا تسجيلات في هذه الدورة.")}</Empty></td></tr>)}
            </tbody>
          </table>
        </div>
      )}

      {open && (
        <Modal title={t("دورة تدريبية جديدة")} onClose={() => setOpen(false)}>
          <form onSubmit={submitTraining}>
            <Alert>{null}</Alert>
            <div className="form-grid">
              <Field label={t("المسمى*")}><input value={tf.title} onChange={(e) => setTf({ ...tf, title: e.target.value })} required minLength={3} /></Field>
              <Field label={t("المزوّد")}><input value={tf.provider} onChange={(e) => setTf({ ...tf, provider: e.target.value })} /></Field>
              <Field label={t("من*")}><input type="date" value={tf.from} onChange={(e) => setTf({ ...tf, from: e.target.value })} required /></Field>
              <Field label={t("إلى*")}><input type="date" value={tf.to} onChange={(e) => setTf({ ...tf, to: e.target.value })} required /></Field>
              <Field label={t("التكلفة")}><input dir="ltr" inputMode="decimal" value={tf.cost} onChange={(e) => setTf({ ...tf, cost: e.target.value.replace(/[^0-9.]/g, "") })} /></Field>
            </div>
            <div className="actions" style={{ marginTop: 12 }}>
              <button type="submit" className="btn btn-primary" disabled={busy || !tf.title.trim() || !tf.from || !tf.to}>{t("إنشاء")}</button>
              <button type="button" className="btn" onClick={() => setOpen(false)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}

      {openEnroll && (
        <Modal title={t("تسجيل موظف في دورة")} onClose={() => setOpenEnroll(false)}>
          <form onSubmit={submitEnroll}>
            <Alert>{null}</Alert>
            <div className="form-grid">
              <Field label={t("الدورة*")}>
                <select value={ef.training} onChange={(e) => setEf({ ...ef, training: e.target.value })} required>
                  <option value="">—</option>
                  {(trainings.data ?? []).map((tr) => (<option key={tr.id} value={tr.id}>{tr.code} — {tr.title}</option>))}
                </select>
              </Field>
              <Field label={t("الموظف*")}>
                <Lookup<HrEmployee> path="/hr/employees" value={ef.employee} onChange={(v) => setEf({ ...ef, employee: v })} label={(x) => `${x.full_name} (${x.code})`} />
              </Field>
            </div>
            <div className="actions" style={{ marginTop: 12 }}>
              <button type="submit" className="btn btn-primary" disabled={busy}>{t("تسجيل")}</button>
              <button type="button" className="btn" onClick={() => setOpenEnroll(false)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}

/** صفحة S6: لوحة تحليلية + توظيف + أداء + تدريب (للمدير). */
export function HrTalentPage() {
  const { t } = useI18n();
  const [error, setError] = useState<string | null>(null);

  return (
    <>
      <PageHeader title={t("المواهب: توظيف · أداء · تدريب")} />
      <Alert>{error}</Alert>
      <AnalyticsStrip refreshKey={1} />
      <RecruitingCard setError={setError} />
      <PerformanceCard setError={setError} />
      <TrainingCard setError={setError} />
    </>
  );
}
