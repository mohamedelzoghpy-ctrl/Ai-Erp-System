/** HR — الرواتب: المكوّنات + المسيرات + الصرف النقدي + السلف + التسويات
 *  (مقسّم من HR.tsx الأحادي — تدقيق 2026-11-18). */
import { useEffect, useState, type FormEvent } from "react";
import { toast } from "../../toast";
import { api } from "../../api";
import { dateTime, money, num } from "../../format";
import { useFetch, usePagedList } from "../../hooks";
import { useI18n } from "../../i18n";
import type {
  HrAdvance,
  HrEmployee,
  HrPayslip,
  HrPayslipLine,
  HrPayrollRun,
  HrSalaryComponent,
  HrSettlement,
} from "../../types";
import { ActiveBadge, Alert, Empty, Field, Loading, Lookup, Modal, PageHeader, Pager } from "../../ui";
import { MONTH_NAMES } from "./shared";

const slipBadge = (s: HrPayrollRun["status"], t: (x: string) => string) => (
  <span className={`badge ${s === "posted" ? "badge-confirmed" : "badge-draft"}`}>{s === "posted" ? t("مُرحَّل") : t("مسودّة")}</span>
);

/** نافذة تفاصيل قسيمة: سطور الربح والخصوم (مجمدة وقت التوليد). */
function PayslipLinesModal({ slip, onClose }: { slip: HrPayslip; onClose: () => void }) {
  const { t } = useI18n();
  const [lines, setLines] = useState<HrPayslipLine[] | null>(null);
  useEffect(() => {
    let cancelled = false;
    api
      .get<HrPayslipLine[]>(`/hr/payslips/${slip.id}`)
      .then((d) => { if (!cancelled) setLines(d); })
      .catch(() => setLines([]));
    return () => { cancelled = true; };
  }, [slip.id]);
  return (
    <Modal title={`${t("قسيمة")} — ${slip.employee_name ?? ""} (${slip.employee_code ?? ""})`} onClose={onClose} wide>
      <table style={{ width: "100%", marginBottom: 14 }}>
        {/* S5256: رأس صريح للجدول (عمودا البند والقيمة) */}
        <thead>
          <tr><th>{t("البند")}</th><th className="num">{t("القيمة")}</th></tr>
        </thead>
        <tbody>
          <tr><td>{t("الأساسي")}</td><td className="num">{money(slip.base_salary)}</td></tr>
          <tr><td>{t("غياب")}</td><td className="num">{slip.absent_days} — {t("أيام إجازة غير مدفوعة")}: {slip.unpaid_leave_days}</td></tr>
          <tr><td>{t("خصم الغياب")}</td><td className="num">{money(slip.absence_deduction)}</td></tr>
        </tbody>
      </table>
      <div className="table-wrap">
        {lines === null ? (
          <Loading />
        ) : lines.length > 0 ? (
          <table>
            <thead>
              <tr><th>{t("البند")}</th><th>{t("النوع")}</th><th className="num">{t("القيمة")}</th></tr>
            </thead>
            <tbody>
              {lines.map((l) => (
                <tr key={l.id}>
                  <td>{l.name}</td>
                  <td><span className={`badge ${l.category === "earning" ? "badge-confirmed" : "badge-off"}`}>{l.category === "earning" ? t("استحقاق") : t("خصم")}</span></td>
                  <td className="num" style={{ color: l.category === "earning" ? undefined : "var(--danger)" }}>{money(l.amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{t("لا بنود.")}</Empty>
        )}
      </div>
      <p style={{ marginTop: 14, textAlign: "end", fontWeight: 700 }}>{t("الصافي")}: <span dir="ltr" style={{ fontSize: 16 }}>{money(slip.net_pay)}</span></p>
    </Modal>
  );
}

/** إدارة مكوّنات راتب موظف (بدلات/خصومات ثابتة أو نسبي). */
function SalaryComponentsCard({ setError }: { setError: (e: string | null) => void }) {
  const { t } = useI18n();
  const [seedMsg, setSeedMsg] = useState<string | null>(null);
  const [emp, setEmp] = useState<HrEmployee | null>(null);
  const list = useFetch(
    () => (emp ? api.get<HrSalaryComponent[]>(`/hr/salary-components?employee_id=${emp.id}`) : Promise.resolve([])),
    `hr-comp-${emp?.id ?? "none"}`,
  );
  const [f, setF] = useState({ category: "earning", name: "", mode: "fixed", value: "" });
  const [busy, setBusy] = useState(false);

  const seedEg = async () => {
    setBusy(true);
    try {
      const out = await api.post<{ created_count: number; skipped_count: number; employees: number }>("/hr/payroll/seed-eg-components", {});
      setSeedMsg(`✅ ${t("أُنشئ")}: ${out.created_count} · ${t("موجود مسبقًا")}: ${out.skipped_count} · ${t("موظفين")}: ${out.employees}`);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const [bulk, setBulk] = useState({ name: "التأمينات الاجتماعية (حصة الموظف)", percent: "" });
  const [bulkMsg, setBulkMsg] = useState<string | null>(null);
  const saveBulk = async (e: FormEvent) => {
    e.preventDefault();
    if (!bulk.name.trim() || bulk.percent === "") return;
    setBusy(true);
    try {
      const out = await api.patch<{ updated_count: number }>("/hr/salary-components/bulk", {
        name: bulk.name.trim(),
        category: "deduction",
        percent_value: Number(bulk.percent),
      });
      setBulkMsg(`✅ ${t("حُدّثت")}: ${out.updated_count} ${t("بنداً بنسبة")} ${bulk.percent}%`);
      list.reload();
    } catch (err) {
      setBulkMsg((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!emp) return;
    setBusy(true);
    try {
      await api.post("/hr/salary-components", {
        employee_id: emp.id,
        category: f.category,
        name: f.name.trim(),
        amount_mode: f.mode,
        fixed_amount: f.mode === "fixed" ? f.value || "0" : null,
        percent_value: f.mode === "percent_of_base" ? f.value || "0" : null,
      });
      setF({ ...f, name: "", value: "" });
      list.reload();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div style={{ padding: "10px 14px", borderBottom: "1px solid var(--border, #e2e8f0)" }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>💵 {t("مكونات الراتب")}</h2>
        <span className="muted" style={{ fontSize: 13 }}>{t("بدلات وخصومات لكل موظف — تدخل في قسيمات أي مسير جديد")}</span>
        <div style={{ marginTop: 8, display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <button type="button" className="btn btn-sm" disabled={busy} onClick={() => void seedEg()}>
            🇪🇬 {t("تهيئة خصومات مصر (تأمينات + ضريبة) لكل الموظفين النشطين")}
          </button>
          {seedMsg && <small className="hint">{seedMsg}</small>}
        </div>
        <details style={{ marginTop: 8 }}>
          <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: 13 }}>✏️ {t("تحديث جماعي لنسبة خصم (بعد البذر)")}</summary>
          <form onSubmit={saveBulk} style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end", marginTop: 8 }}>
            <Field label={t("اسم البند")}>
              <input list="eg-deduction-names" value={bulk.name} onChange={(e) => setBulk({ ...bulk, name: e.target.value })} maxLength={100} style={{ minWidth: 260 }} />
              <datalist id="eg-deduction-names">
                <option value="التأمينات الاجتماعية (حصة الموظف)" />
                <option value="ضريبة الدخل المصري" />
              </datalist>
            </Field>
            <Field label={t("النسبة الجديدة %")}>
              <input type="number" min="0" max="100" step="0.01" dir="ltr" value={bulk.percent} onChange={(e) => setBulk({ ...bulk, percent: e.target.value })} style={{ width: 110 }} />
            </Field>
            <button type="submit" className="btn btn-primary btn-sm" disabled={busy || bulk.percent === ""}>{t("تحديث للكل")}</button>
            {bulkMsg && <small className="hint">{bulkMsg}</small>}
          </form>
        </details>
      </div>
      <div style={{ padding: "10px 14px" }}>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <div style={{ minWidth: 240 }}>
            <Lookup<HrEmployee>
              path="/hr/employees"
              value={emp}
              onChange={setEmp}
              label={(x) => `${x.full_name} (${x.code})`}
              placeholder={t("اختر موظفاً…")}
            />
          </div>
        </div>
        {emp && (
          <>
            <form onSubmit={submit} style={{ margin: "10px 0" }}>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end" }}>
                <Field label={t("النوع")}>
                  <select value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}>
                    <option value="earning">{t("استحقاق (بدل/علاوة)")}</option>
                    <option value="deduction">{t("خصم")}</option>
                  </select>
                </Field>
                <Field label={t("الاسم*")}>
                  <input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required maxLength={100} />
                </Field>
                <Field label={t("نمط القيمة")}>
                  <select value={f.mode} onChange={(e) => setF({ ...f, mode: e.target.value })}>
                    <option value="fixed">{t("مبلغ ثابت")}</option>
                    <option value="percent_of_base">{t("نسبة من الأساسي")}</option>
                  </select>
                </Field>
                <Field label={f.mode === "fixed" ? t("المبلغ*") : t("النسبة (0-100)*")}>
                  <input dir="ltr" inputMode="decimal" value={f.value} onChange={(e) => setF({ ...f, value: e.target.value.replace(/[^0-9.]/g, "") })} required />
                </Field>
                <button type="submit" className="btn btn-primary" disabled={busy}>{t("+ إضافة")}</button>
              </div>
            </form>
            <div className="table-wrap">
              {(list.data ?? []).length > 0 ? (
                <table>
                  <thead>
                    <tr><th>{t("الاسم")}</th><th>{t("النوع")}</th><th className="num">{t("القيمة")}</th><th>{t("الحالة")}</th><th /></tr>
                  </thead>
                  <tbody>
                    {(list.data ?? []).map((c) => (
                      <tr key={c.id}>
                        <td>{c.name}</td>
                        <td><span className={`badge ${c.category === "earning" ? "badge-confirmed" : "badge-off"}`}>{c.category === "earning" ? t("استحقاق") : t("خصم")}</span></td>
                        <td className="num">{c.amount_mode === "fixed" ? money(c.fixed_amount ?? "0") : `${c.percent_value}%`}</td>
                        <td><ActiveBadge active={c.is_active} /></td>
                        <td className="actions">
                          <button className={`btn-toggle ${c.is_active ? "btn-toggle-off" : "btn-toggle-on"}`} onClick={async () => { try { await api.patch(`/hr/salary-components/${c.id}`, { is_active: !c.is_active }); list.reload(); } catch (err) { setError((err as Error).message); } }}>{c.is_active ? t("إيقاف") : t("تفعيل")}</button>{" "}
                          <button className="btn-delete" onClick={async () => { try { await api.del(`/hr/salary-components/${c.id}`); list.reload(); } catch (err) { setError((err as Error).message); } }}>
                            {t("حذف")}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <Empty>{t("لا مكونات لهذا الموظف — الراتب سيكون الأساسي فقط.")}</Empty>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}

/** السلف/القروض: مبلغ على أقساط شهرية تُخصم آلياً في قسائم المسير. */
function AdvancesCard({ setError }: { setError: (e: string | null) => void }) {
  const { t } = useI18n();
  const now = new Date();
  const [limits, setLimits] = useState<{ user_id: number; username: string; max_amount: number }[]>([]);
  const [limitUsers, setLimitUsers] = useState<{ id: number; username: string }[]>([]);
  const [limitUser, setLimitUser] = useState("");
  const [limitAmount, setLimitAmount] = useState("");
  const [limitMsg, setLimitMsg] = useState<string | null>(null);
  const [emp, setEmp] = useState<HrEmployee | null>(null);

  const reloadLimits = async () => {
    try {
      const page = await api.get<{ limits: { user_id: number; username: string; max_amount: number }[]; users: { id: number; username: string }[] }>("/hr/approval-limits");
      setLimits(page.limits);
      setLimitUsers(page.users);
    } catch { /* عرض اللوطات اختياري */ }
  };
  useEffect(() => {
    const schedule = window.setTimeout(() => { void reloadLimits(); }, 0);
    return () => window.clearTimeout(schedule);
  }, []);
  const list = useFetch(
    () => (emp ? api.get<HrAdvance[]>(`/hr/advances?employee_id=${emp.id}`) : api.get<HrAdvance[]>("/hr/advances")),
    `hr-adv-${emp?.id ?? "all"}`,
  );
  const [f, setF] = useState({ amount: "", count: "10", y: now.getFullYear(), m: now.getMonth() + 1, notes: "" });
  const [busy, setBusy] = useState(false);

  const saveLimit = async (e: FormEvent) => {
    e.preventDefault();
    if (!limitUser) return;
    try {
      await api.put(`/hr/approval-limits/${limitUser}`, { max_amount: limitAmount === "" ? null : Number(limitAmount) });
      setLimitMsg(`✅ ${t("حُفظ حد الموافقة")}`);
      setLimitAmount("");
      void reloadLimits();
    } catch (err) {
      setLimitMsg((err as Error).message);
    }
  };
  const removeLimit = async (userId: number) => {
    try {
      await api.put(`/hr/approval-limits/${userId}`, { max_amount: null });
      void reloadLimits();
    } catch (err) {
      setLimitMsg((err as Error).message);
    }
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!emp) return;
    setBusy(true);
    try {
      await api.post("/hr/advances", {
        employee_id: emp.id,
        amount: f.amount,
        installments_count: Number(f.count || "1"),
        start_year: Number(f.y),
        start_month: Number(f.m),
        notes: f.notes.trim() || null,
      });
      setF({ ...f, amount: "", notes: "" });
      list.reload();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  const ADV_STATUS: Record<HrAdvance["status"], string> = { active: t("نشطة"), completed: t("مسددة"), cancelled: t("ملغاة") };

  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <details style={{ marginBottom: 12 }}>
        <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: 13 }}>🔐 {t("حدود الموافقة على السلف")}</summary>
        <form onSubmit={saveLimit} className="toolbar page-actions" style={{ marginTop: 8, alignItems: "flex-end" }}>
          <Field label={t("المستخدم (مدير)")}>
            <select value={limitUser} onChange={(e) => setLimitUser(e.target.value)}>
              <option value="">— {t("اختر")} —</option>
              {limitUsers.map((u) => <option key={u.id} value={u.id}>{u.username}</option>)}
            </select>
          </Field>
          <Field label={t("الحد الأقصى (فارغ = إلغاء الحد)")}>
            <input type="number" min="0" step="0.01" value={limitAmount} onChange={(e) => setLimitAmount(e.target.value)} />
          </Field>
          <button type="submit" className="btn btn-sm" disabled={busy || !limitUser}>{t("حفظ الحد")}</button>
          {limitMsg && <small className="hint">{limitMsg}</small>}
        </form>
        {limits.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead><tr><th>{t("المستخدم")}</th><th className="num">{t("الحد الأقصى")}</th><th /></tr></thead>
              <tbody>
                {limits.map((l) => (
                  <tr key={l.user_id}>
                    <td>{l.username}</td>
                    <td className="num">{num(l.max_amount)}</td>
                    <td><button type="button" className="btn-delete" onClick={() => void removeLimit(l.user_id)}>{t("إلغاء الحد")}</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <small className="hint">{t("ما يتجاوز حد أي مدير يُرفض تلقائيًا عند إنشاء السلفة — مدير المنصة ودور admin يتجاوزان.")}</small>
      </details>
      <div style={{ padding: "10px 14px", borderBottom: "1px solid var(--border, #e2e8f0)" }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>💳 {t("سلف الموظفين")}</h2>
        <span className="muted" style={{ fontSize: 13 }}>{t("تُخصم أقساطها آلياً في قسائم المسير داخل نطاقها — الحذف مقفل بعد أول قسط")}</span>
      </div>
      <div style={{ padding: "10px 14px" }}>
        <div style={{ minWidth: 240, maxWidth: 420 }}>
          <Lookup<HrEmployee>
            path="/hr/employees"
            value={emp}
            onChange={setEmp}
            label={(x) => `${x.full_name} (${x.code})`}
            placeholder={t("اختر موظفاً…")}
          />
        </div>
        {emp && (
          <form onSubmit={submit} style={{ margin: "10px 0" }}>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end" }}>
              <Field label={t("المبلغ*")}>
                <input dir="ltr" inputMode="decimal" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value.replace(/[^0-9.]/g, "") })} required />
              </Field>
              <Field label={t("عدد الأقساط*")}>
                <input dir="ltr" inputMode="numeric" value={f.count} onChange={(e) => setF({ ...f, count: e.target.value.replace(/[^0-9]/g, "") })} required />
              </Field>
              <Field label={t("يبدأ السداد من*")}>
                <div style={{ display: "flex", gap: 6 }}>
                  <select value={f.m} onChange={(e) => setF({ ...f, m: Number(e.target.value) })}>
                    {MONTH_NAMES.map((m, i) => (<option key={m} value={i + 1}>{m}</option>))}
                  </select>
                  <input dir="ltr" type="number" min={2000} max={2999} value={f.y} onChange={(e) => setF({ ...f, y: Number(e.target.value) })} style={{ width: 76 }} />
                </div>
              </Field>
              <button type="submit" className="btn btn-primary" disabled={busy}>{t("+ تسجيل سلفة")}</button>
            </div>
          </form>
        )}
        <div className="table-wrap">
          {(list.data ?? []).length > 0 ? (
            <table>
              <thead>
                <tr><th>{t("الموظف")}</th><th className="num">{t("المبلغ")}</th><th className="num">{t("أقساط")}</th><th>{t("تبدأ")}</th><th>{t("الحالة")}</th><th /></tr>
              </thead>
              <tbody>
                {(list.data ?? []).map((a) => (
                  <tr key={a.id}>
                    <td>{a.employee_name} <span className="muted">({a.employee_code})</span></td>
                    <td className="num">{money(a.amount)}</td>
                    <td className="num">{a.installments_count}</td>
                    <td dir="ltr">{MONTH_NAMES[a.start_month - 1]} {a.start_year}</td>
                    <td><span className={`badge ${a.status === "active" ? "badge-draft" : "badge-off"}`}>{ADV_STATUS[a.status]}</span></td>
                    <td className="actions">
                      {a.status === "active" && (
                        <>
                          <button className="btn btn-sm" onClick={async () => { try { await api.patch(`/hr/advances/${a.id}`, { status: "completed" }); list.reload(); } catch (err) { setError((err as Error).message); } }}>{t("مسددة")}</button>{" "}
                          <button className="btn btn-sm" onClick={async () => { try { await api.patch(`/hr/advances/${a.id}`, { status: "cancelled" }); list.reload(); } catch (err) { setError((err as Error).message); } }}>{t("إلغاء")}</button>{" "}
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty>{t("لا سلف مسجلة.")}</Empty>
          )}
        </div>
      </div>
    </div>
  );
}

/** التسويات النهائية: EOSB + رصيد إجازات مدفوعة − سلف متبقية. */
function SettlementsCard({ setError }: { setError: (e: string | null) => void }) {
  const { t } = useI18n();
  const [note, setNoteInternal] = useState<string | null>(null);
  const list = useFetch(() => api.get<HrSettlement[]>("/hr/settlements"), "hr-settlements");
  const [emp, setEmp] = useState<HrEmployee | null>(null);
  const [busy, setBusy] = useState(false);

  const create = async () => {
    if (!emp) return;
    setBusy(true);
    setError(null);
    try {
      await api.post(`/hr/employees/${emp.id}/settlement`, { note: null });
      setNoteInternal(t("تم إنشاء التسوية النهائية."));
      list.reload();
      setEmp(null);
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div style={{ padding: "10px 14px", borderBottom: "1px solid var(--border, #e2e8f0)" }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>🧾 {t("التسويات النهائية (EOSB)")}</h2>
        <span className="muted" style={{ fontSize: 13 }}>{`21 ${t("يوم لكل سنة من أول 5 سنوات ثم 30 — تُنشأ بعد إنهاء الخدمة، سجل واحد لكل موظف")}`}</span>
      </div>
      <div style={{ padding: "10px 14px" }}>
        {note && <p style={{ fontSize: 13, color: "var(--ok)", margin: "0 0 8px" }}>{note}</p>}
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end", marginBottom: 12, minWidth: 240 }}>
          <div style={{ minWidth: 240 }}>
            <Lookup<HrEmployee>
              path="/hr/employees?employee_status=terminated"
              value={emp}
              onChange={setEmp}
              label={(x) => `${x.full_name} (${x.code})`}
              placeholder={t("اختر موظفاً منتهاً للخدمة…")}
            />
          </div>
          <button className="btn btn-primary" disabled={busy || !emp} onClick={() => void create()}>⚖️ {t("احسب التسوية")}</button>
        </div>
        <div className="table-wrap">
          {(list.data ?? []).length > 0 ? (
            <table>
              <thead>
                <tr>
                  <th>{t("الموظف")}</th>
                  <th>{t("تاريخ الإنهاء")}</th>
                  <th className="num">{t("سنوات الخدمة")}</th>
                  <th className="num">EOSB</th>
                  <th className="num">{t("إجازات متبقية")}</th>
                  <th className="num">{t("سلف متبقية")}</th>
                  <th className="num">{t("الإجمالي")}</th>
                </tr>
              </thead>
              <tbody>
                {(list.data ?? []).map((s) => (
                  <tr key={s.id}>
                    <td><strong>{s.employee_name}</strong> <span className="muted">({s.employee_code})</span></td>
                    <td>{s.termination_date}</td>
                    <td className="num">{s.service_years}</td>
                    <td className="num">{money(s.eosb_amount)} <span className="muted">({s.eosb_days} {t("يوم")})</span></td>
                    <td className="num">{s.unused_leave_amount !== "0.00" ? money(s.unused_leave_amount) : "—"}</td>
                    <td className="num" style={{ color: s.advances_remaining !== "0.00" ? "var(--danger)" : undefined }}>{s.advances_remaining !== "0.00" ? money(s.advances_remaining) : "—"}</td>
                    <td className="num" style={{ fontWeight: 700 }}>{money(s.total_due)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty>{t("لا تسويات نهائية بعد.")}</Empty>
          )}
        </div>
      </div>
    </div>
  );
}

/** صفحة الرواتب: مسيرات شهرية — توليد آلي من الحضور والإجازات + ترحيل محاسبي. */
export function HrPayrollPage() {
  const { t } = useI18n();
  const now = new Date();
  const runs = usePagedList<HrPayrollRun>("/hr/payroll-runs", {});
  const [openNew, setOpenNew] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [f, setF] = useState({ year: now.getFullYear(), month: now.getMonth() + 1, note: "" });
  const [openRun, setOpenRun] = useState<HrPayrollRun | null>(null);
  const [slips, setSlips] = useState<HrPayslip[] | null>(null);
  const [linesFor, setLinesFor] = useState<HrPayslip | null>(null);
  // صرف المسير المُرحَّل نقديًا (سند يُقفل رواتب مستحقة 2140 مقابل خزينة/بنك)
  const [payFor, setPayFor] = useState<HrPayrollRun | null>(null);
  const [payF, setPayF] = useState<{ safe_id: number | null; bank_id: number | null; paid_on: string; note: string }>(() => ({
    safe_id: null, bank_id: null, paid_on: new Date().toISOString().slice(0, 10), note: "",
  }));
  const safes = useFetch(() => api.get<{ id: number; name: string; is_active: boolean }[]>("/safes"), "payroll-safes");
  const banks = useFetch(() => api.get<{ id: number; name: string; is_active: boolean }[]>("/banks"), "payroll-banks");

  const loadSlips = (run: HrPayrollRun) => {
    setOpenRun(run);
    setSlips(null);
    api
      .get<HrPayslip[]>(`/hr/payroll-runs/${run.id}/payslips`)
      .then(setSlips)
      .catch((e: Error) => { setError(e.message); setSlips([]); });
  };

  const createRun = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const run = await api.post<HrPayrollRun>("/hr/payroll-runs", { year: Number(f.year), month: Number(f.month), note: f.note.trim() || null });
      setOpenNew(false);
      setNote(t(`تم توليد مسير ${MONTH_NAMES[run.month - 1]} ${run.year} كمسودّة بموظف ${run.employees_count}.`));
      runs.reload();
      loadSlips(run);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const recalc = async (run: HrPayrollRun) => {
    setBusy(true);
    setError(null);
    try {
      const fresh = await api.post<HrPayrollRun>(`/hr/payroll-runs/${run.id}/recalculate`, {});
      setNote(t("أعيد توليد القسائم ببيانات الحضور والإجازات الحالية."));
      runs.reload();
      loadSlips(fresh);
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  const del = async (run: HrPayrollRun) => {
    setBusy(true);
    setError(null);
    try {
      await api.del(`/hr/payroll-runs/${run.id}`);
      setNote(t("تم حذف المسير."));
      if (openRun?.id === run.id) { setOpenRun(null); setSlips(null); }
      runs.reload();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  const post = async (run: HrPayrollRun) => {
    setBusy(true);
    setError(null);
    try {
      const fresh = await api.post<HrPayrollRun>(`/hr/payroll-runs/${run.id}/post`, { note: null });
      setNote(t(`تم ترحيل المسير وإنشاء قيد محاسبي #${fresh.journal_entry_id}.`));
      runs.reload();
      loadSlips(fresh);
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  const payRun = async (e: FormEvent) => {
    e.preventDefault();
    if (!payFor) return;
    setBusy(true);
    setError(null);
    try {
      const fresh = await api.post<HrPayrollRun>(`/hr/payroll-runs/${payFor.id}/pay`, {
        safe_id: payF.safe_id,
        bank_id: payF.bank_id,
        paid_on: payF.paid_on || null,
        note: payF.note.trim() || null,
      });
      setPayFor(null);
      toast(t(`تم صرف مسير ${MONTH_NAMES[fresh.month - 1]} ${fresh.year} بسند #${fresh.paid_payment_id} — الصافي ${money(fresh.total_net)}`));
      runs.reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader title={t("الرواتب")} />
      <Alert>{error}</Alert>
      {note && (
        <div style={{ marginBottom: 10, padding: "8px 12px", borderRadius: 8, fontSize: 13, background: "var(--ok-bg)", color: "var(--ok)" }}>
          {note}
        </div>
      )}

      <div className="toolbar" style={{ display: "flex", gap: 8, marginBottom: 14 }}>
        <button className="btn btn-primary" onClick={() => { setError(null); setF({ year: now.getFullYear(), month: now.getMonth() + 1, note: "" }); setOpenNew(true); }}>
          {"+ "}{t("مسير شهري جديد")}
        </button>
      </div>

      <div className="card table-wrap">
        {runs.loading && !runs.data ? (
          <Loading />
        ) : (runs.data ?? []).length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>{t("الشهر")}</th>
                <th className="num">{t("موظفون")}</th>
                <th className="num">{t("الإجمالي")}</th>
                <th className="num">{t("الخصومات")}</th>
                <th className="num">{t("الصافي")}</th>
                <th>{t("الحالة")}</th>
                <th>{t("تم الترحيل")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {(runs.data ?? []).map((r) => (
                <tr key={r.id}>
                  <td><strong dir="ltr">{MONTH_NAMES[r.month - 1]} {r.year}</strong></td>
                  <td className="num">{r.employees_count}</td>
                  <td className="num">{money(r.total_gross)}</td>
                  <td className="num" style={{ color: r.total_deductions !== "0.00" ? "var(--danger)" : undefined }}>{money(r.total_deductions)}</td>
                  <td className="num" style={{ fontWeight: 700 }}>{money(r.total_net)}</td>
                  <td>{slipBadge(r.status, t)}</td>
                  <td>{r.posted_at ? dateTime(r.posted_at) : "—"}</td>
                  <td className="actions">
                    <button className="btn-view" onClick={() => loadSlips(r)}>{t("تفاصيل")}</button>{" "}
                    {r.status === "draft" && (
                      <>
                        <button className="btn btn-sm" disabled={busy} onClick={() => void recalc(r)}>{t("إعادة حساب")}</button>{" "}
                        <button className="btn btn-sm" disabled={busy} style={{ color: "#15803d", borderColor: "#15803d" }} onClick={() => void post(r)}>⇪ {t("ترحيل")}</button>{" "}
                        <button className="btn-delete" disabled={busy} onClick={() => void del(r)}>{t("حذف")}</button>
                      </>
                    )}
                    {r.status === "posted" && (
                      <>
                        {r.paid_payment_id ? (
                          <button className="btn btn-sm" disabled title={t(`مصروف بسند #${r.paid_payment_id}`)}>✓ {t("مصروف")}</button>
                        ) : (
                          <button
                            className="btn btn-sm"
                            style={{ color: "#15803d", borderColor: "#15803d" }}
                            onClick={() => { setPayFor(r); setPayF({ safe_id: null, bank_id: null, paid_on: new Date().toISOString().slice(0, 10), note: "" }); setError(null); }}
                          >
                            💸 {t("صرف")}
                          </button>
                        )}{" "}
                        <button
                          className="btn btn-sm"
                          style={{ color: "var(--accent)", borderColor: "var(--accent)" }}
                          onClick={() => { try { void api.download(`/hr/payroll-runs/${r.id}/wps.csv`, `wps-${r.year}-${String(r.month).padStart(2, "0")}.csv`); } catch (err) { setError((err as Error).message); } }}
                        >
                          ⤓ {t("ملف WPS")}
                        </button>
                        <button className="btn btn-sm" onClick={() => { try { void api.download(`/hr/payroll-runs/${r.id}/form-6h.xlsx`, `form6h-${r.year}-${String(r.month).padStart(2, "0")}.xlsx`); } catch (err) { setError((err as Error).message); } }}>
                          📄 6ح
                        </button>
                        <button className="btn btn-sm" onClick={() => { try { void api.download(`/hr/payroll-runs/${r.id}/form-4.xlsx`, `form4-${r.year}-${String(r.month).padStart(2, "0")}.xlsx`); } catch (err) { setError((err as Error).message); } }}>
                          📄 إقرار ضريبة
                        </button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{t("لا مسيرات بعد — أنشئ مسير الشهر الحالي أو السابق.")}</Empty>
        )}
      </div>
      <Pager list={runs} />

      {openRun && (
        <Modal
          title={`${t("قسائم")} — ${MONTH_NAMES[openRun.month - 1]} ${openRun.year} ${openRun.status === "posted" ? `(${t("مُرحَّل")})` : ""}`}
          onClose={() => { setOpenRun(null); setSlips(null); }}
          wide
        >
          <div className="table-wrap">
            {slips === null ? (
              <Loading />
            ) : slips.length > 0 ? (
              <table>
                <thead>
                  <tr>
                    <th>{t("الموظف")}</th>
                    <th className="num">{t("الأساسي")}</th>
                    <th className="num">{t("غياب")}</th>
                    <th className="num">{t("خصم الغياب")}</th>
                    <th className="num">{t("استحقاقات")}</th>
                    <th className="num">{t("خصومات")}</th>
                    <th className="num">{t("الصافي")}</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {slips.map((s) => (
                    <tr key={s.id}>
                      <td><strong>{s.employee_name}</strong> <span className="muted">({s.employee_code})</span></td>
                      <td className="num">{money(s.base_salary)}</td>
                      <td className="num">{s.absent_days || "—"}</td>
                      <td className="num">{s.absence_deduction !== "0.00" ? money(s.absence_deduction) : "—"}</td>
                      <td className="num">{s.total_earnings !== "0.00" ? money(s.total_earnings) : "—"}</td>
                      <td className="num" style={{ color: s.total_deductions !== "0.00" ? "var(--danger)" : undefined }}>{s.total_deductions !== "0.00" ? money(s.total_deductions) : "—"}</td>
                      <td className="num" style={{ fontWeight: 700 }}>{money(s.net_pay)}</td>
                      <td className="actions">
                        <button className="btn btn-sm" onClick={() => setLinesFor(s)}>{t("البنود")}</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <Empty>{t("المسير بلا قسائم (لا موظف براتب معروف).")}</Empty>
            )}
          </div>
        </Modal>
      )}

      {linesFor && <PayslipLinesModal slip={linesFor} onClose={() => setLinesFor(null)} />}

      {openNew && (
        <Modal title={t("مسير شهري جديد")} onClose={() => setOpenNew(false)}>
          <form onSubmit={createRun}>
            <Alert>{error}</Alert>
            <div className="form-grid">
              <Field label={t("السنة*")}>
                <input dir="ltr" type="number" min={2000} max={2999} value={f.year} onChange={(e) => setF({ ...f, year: Number(e.target.value) })} required />
              </Field>
              <Field label={t("الشهر*")}>
                <select value={f.month} onChange={(e) => setF({ ...f, month: Number(e.target.value) })}>
                  {MONTH_NAMES.map((m, i) => (<option key={m} value={i + 1}>{m}</option>))}
                </select>
              </Field>
              <Field label={t("ملاحظة")}>
                <input value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} />
              </Field>
            </div>
            <p className="muted" style={{ fontSize: 13 }}>{t("سيُولَّد تلقائياً: الأساسي + المكونات − خصم الغياب والإجازات غير المدفوعة — لكل موظف نشط براتب معروف.")}</p>
            <div className="form-actions" style={{ marginTop: 14 }}>
              <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? t("جارٍ التوليد…") : t("توليد المسير")}</button>
              <button type="button" className="btn" onClick={() => setOpenNew(false)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}

      {payFor && (
        <Modal title={t(`صرف مسير ${MONTH_NAMES[payFor.month - 1]} ${payFor.year}`)} onClose={() => setPayFor(null)}>
          <form onSubmit={payRun}>
            <Alert>{error}</Alert>
            <div className="form-grid">
              <Field label={t("الخزينة")}>
                <select value={payF.safe_id ?? ""} onChange={(e) => setPayF({ ...payF, safe_id: e.target.value ? Number(e.target.value) : null, bank_id: null })}>
                  <option value="">{t("— اختر —")}</option>
                  {(safes.data ?? []).filter((s) => s.is_active).map((s) => (<option key={s.id} value={s.id}>{s.name}</option>))}
                </select>
              </Field>
              <Field label={t("أو بنك")}>
                <select value={payF.bank_id ?? ""} onChange={(e) => setPayF({ ...payF, bank_id: e.target.value ? Number(e.target.value) : null, safe_id: null })}>
                  <option value="">{t("— اختر —")}</option>
                  {(banks.data ?? []).filter((b) => b.is_active).map((b) => (<option key={b.id} value={b.id}>{b.name}</option>))}
                </select>
              </Field>
              <Field label={t("تاريخ الصرف")}>
                <input dir="ltr" type="date" value={payF.paid_on} onChange={(e) => setPayF({ ...payF, paid_on: e.target.value })} />
              </Field>
              <Field label={t("ملاحظة")}>
                <input value={payF.note} onChange={(e) => setPayF({ ...payF, note: e.target.value })} />
              </Field>
            </div>
            <p className="muted" style={{ fontSize: 13 }}>
              {t(`سند دفع بقيمة ${money(payFor.total_net)} يُقفل «رواتب مستحقة (2140)» مقابل الخزينة/البنك — ويظهر في شاشة الدفعات، وإلغاؤه يعيد المسير قابلًا للصرف.`)}
            </p>
            <div className="form-actions" style={{ marginTop: 14 }}>
              <button type="submit" className="btn btn-primary" disabled={busy || (payF.safe_id === null && payF.bank_id === null)}>
                {busy ? t("جارٍ الصرف…") : t("صرف الآن")}
              </button>
              <button type="button" className="btn" onClick={() => setPayFor(null)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}

      <SalaryComponentsCard setError={setError} />
      <AdvancesCard setError={setError} />
      <SettlementsCard setError={setError} />
    </>
  );
}
