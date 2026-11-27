/** HR — الموظفون وملف الموظف: القائمة + العقود + المستندات + السجل الوظيفي
 *  (مقسّم من HR.tsx الأحادي — تدقيق 2026-11-18). */
import { useState, type FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../../api";
import { dateTime, money } from "../../format";
import { useFetch, usePagedList } from "../../hooks";
import { useI18n } from "../../i18n";
import type {
  Branch,
  Department,
  EmployeeStatus,
  HrContract,
  HrEmployee,
  HrEmployeeDetail,
  HrGrade,
  HrJobTitle,
  HrSummary,
} from "../../types";
import { Alert, Empty, Field, Loading, Modal, PageHeader } from "../../ui";
import { CONTRACT_KIND, DOC_TYPE, MOVE_TYPE, STATUS, StatusBadgeHr } from "./shared";
import { useAuth } from "../../auth";

/** نموذج موحد لبيانات الموظف (إضافة/تعديل). */
function useEmployeeForm(
  employee: HrEmployee | null,
  departments: Department[],
  titles: HrJobTitle[],
  grades: HrGrade[],
  branches: Branch[],
  employees: HrEmployee[],
) {
  const staff = employees.filter((e) => !employee || e.id !== employee.id);
  const base = {
    full_name: employee?.full_name ?? "",
    national_id: employee?.national_id ?? "",
    insurance_number: employee?.insurance_number ?? "",
    phone: employee?.phone ?? "",
    email: employee?.email ?? "",
    gender: employee?.gender ?? ("" as "" | "male" | "female"),
    birth_date: employee?.birth_date ?? "",
    nationality: employee?.nationality ?? "",
    department_id: String(employee?.department_id ?? ""),
    job_title_id: String(employee?.job_title_id ?? ""),
    grade_id: String(employee?.grade_id ?? ""),
    branch_id: String(employee?.branch_id ?? ""),
    manager_id: String(employee?.manager_id ?? ""),
    hire_date: employee?.hire_date ?? new Date().toISOString().slice(0, 10),
    basic_salary: employee?.basic_salary ?? "",
    status: (employee?.status ?? "active") as EmployeeStatus,
    address: employee?.address ?? "",
    notes: employee?.notes ?? "",
  };
  const [formState, setFormState] = useState<{ employeeId: number | null; value: typeof base }>({ employeeId: employee?.id ?? null, value: base });
  const f = formState.employeeId === (employee?.id ?? null) ? formState.value : base;
  const setF = (value: typeof base | ((current: typeof base) => typeof base)) =>
    setFormState((current) => {
      const employeeId = employee?.id ?? null;
      const currentValue = current.employeeId === employeeId ? current.value : base;
      return { employeeId, value: typeof value === "function" ? value(currentValue) : value };
    });
  const reset = () => setF(base);
  const body = () => {
    const num = (v: string): number | null => (v === "" ? null : Number(v));
    return {
      full_name: f.full_name.trim(),
      national_id: f.national_id.trim() || null,
      insurance_number: f.insurance_number.trim() || null,
      phone: f.phone.trim() || null,
      email: f.email.trim() || null,
      gender: f.gender || null,
      birth_date: f.birth_date || null,
      nationality: f.nationality.trim() || null,
      department_id: num(f.department_id),
      job_title_id: num(f.job_title_id),
      grade_id: num(f.grade_id),
      branch_id: num(f.branch_id),
      manager_id: num(f.manager_id),
      hire_date: f.hire_date || undefined,
      basic_salary: f.basic_salary === "" ? null : f.basic_salary,
      status: f.status,
      address: f.address.trim() || null,
      notes: f.notes.trim() || null,
    };
  };
  const form = (
    <div className="form-grid">
      <Field label="الاسم الكامل*">
        <input value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} required maxLength={200} />
      </Field>
      <Field label="الرقم القومي / الهوية">
        <input dir="ltr" value={f.national_id} onChange={(e) => setF({ ...f, national_id: e.target.value })} maxLength={40} />
      </Field>
      <Field label="رقم التأمين الاجتماعي">
        <input dir="ltr" value={f.insurance_number} onChange={(e) => setF({ ...f, insurance_number: e.target.value })} maxLength={40} />
      </Field>
      <Field label="الهاتف">
        <input dir="ltr" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} maxLength={40} />
      </Field>
      <Field label="البريد الإلكتروني">
        <input dir="ltr" type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} maxLength={150} />
      </Field>
      <Field label="الجنس">
        <select value={f.gender} onChange={(e) => setF({ ...f, gender: e.target.value as "" | "male" | "female" })}>
          <option value="">—</option>
          <option value="male">ذكر</option>
          <option value="female">أنثى</option>
        </select>
      </Field>
      <Field label="تاريخ الميلاد">
        <input type="date" value={f.birth_date} onChange={(e) => setF({ ...f, birth_date: e.target.value })} />
      </Field>
      <Field label="الجنسية">
        <input value={f.nationality} onChange={(e) => setF({ ...f, nationality: e.target.value })} maxLength={80} />
      </Field>
      <Field label="الإدارة">
        <select value={f.department_id} onChange={(e) => setF({ ...f, department_id: e.target.value })}>
          <option value="">—</option>
          {departments.map((d) => (<option key={d.id} value={d.id}>{d.name}</option>))}
        </select>
      </Field>
      <Field label="المسمى الوظيفي">
        <select value={f.job_title_id} onChange={(e) => setF({ ...f, job_title_id: e.target.value })}>
          <option value="">—</option>
          {titles.filter((t) => t.is_active).map((t) => (<option key={t.id} value={t.id}>{t.name}</option>))}
        </select>
      </Field>
      <Field label="الدرجة الوظيفية">
        <select value={f.grade_id} onChange={(e) => setF({ ...f, grade_id: e.target.value })}>
          <option value="">—</option>
          {grades.filter((g) => g.is_active).map((g) => (<option key={g.id} value={g.id}>{g.name}</option>))}
        </select>
      </Field>
      <Field label="الفرع">
        <select value={f.branch_id} onChange={(e) => setF({ ...f, branch_id: e.target.value })}>
          <option value="">—</option>
          {branches.map((b) => (<option key={b.id} value={b.id}>{b.name}</option>))}
        </select>
      </Field>
      {!employee && (
        <Field label="تاريخ المباشرة">
          <input type="date" value={f.hire_date} onChange={(e) => setF({ ...f, hire_date: e.target.value })} />
        </Field>
      )}
      <Field label="المدير المباشر">
        <select value={f.manager_id} onChange={(e) => setF({ ...f, manager_id: e.target.value })}>
          <option value="">—</option>
          {staff.map((s) => (<option key={s.id} value={s.id}>{s.full_name} ({s.code})</option>))}
        </select>
      </Field>
      <Field label="الراتب الأساسي">
        <input dir="ltr" inputMode="decimal" value={f.basic_salary} onChange={(e) => setF({ ...f, basic_salary: e.target.value.replace(/[^0-9.]/g, "") })} placeholder="اختياري" />
      </Field>
      <Field label="الحالة">
        <select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value as EmployeeStatus })}>
          {Object.entries(STATUS).map(([k, v]) => (<option key={k} value={k}>{v}</option>))}
        </select>
      </Field>
      <Field label="العنوان">
        <input value={f.address} onChange={(e) => setF({ ...f, address: e.target.value })} />
      </Field>
      <Field label="ملاحظات">
        <input value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} />
      </Field>
    </div>
  );
  return { f, reset, body, form };
}

/** قائمة الموظفين: بحث وتصفية وترقيم، مع إضافة/تعديل/حذف والانتقال لملف الموظف. */
export function HrEmployees() {
  const { t } = useI18n();
  const { can } = useAuth();
  const canViewSalary = can("hr.employee.salary_view");
  const navigate = useNavigate();
  const summary = useFetch(() => api.get<HrSummary>("/hr/summary"), "hr-summary");
  const departments = useFetch(() => api.get<Department[]>("/company/departments"), "hr-departments");
  const titles = useFetch(() => api.get<HrJobTitle[]>("/hr/job-titles"), "hr-titles");
  const grades = useFetch(() => api.get<HrGrade[]>("/hr/grades"), "hr-grades");
  const branches = useFetch(() => api.get<Branch[]>("/company/branches"), "hr-branches");
  const employees = useFetch(() => api.get<HrEmployee[]>("/hr/employees?limit=200"), "hr-employees-all");

  const [search, setSearch] = useState("");
  const [statusF, setStatusF] = useState("");
  const [deptF, setDeptF] = useState("");
  const list = usePagedList<HrEmployee>("/hr/employees", {
    search,
    employee_status: statusF || undefined,
    department_id: deptF || undefined,
  });

  const [openAdd, setOpenAdd] = useState(false);
  const [editing, setEditing] = useState<HrEmployee | null>(null);
  const [confirmDel, setConfirmDel] = useState<HrEmployee | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const addForm = useEmployeeForm(null, departments.data ?? [], titles.data ?? [], grades.data ?? [], branches.data ?? [], employees.data ?? []);
  const editForm = useEmployeeForm(editing, departments.data ?? [], titles.data ?? [], grades.data ?? [], branches.data ?? [], employees.data ?? []);

  const refreshAll = () => {
    list.reload();
    summary.reload();
    employees.reload();
  };

  const submitAdd = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const created = await api.post<HrEmployee>("/hr/employees", addForm.body());
      setOpenAdd(false);
      addForm.reset();
      setNote(`${t("تم إنشاء ملف الموظف «")}${created.full_name}${t("» بكود ")}${created.code}${t(".")}`);
      refreshAll();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const submitEdit = async (e: FormEvent) => {
    e.preventDefault();
    if (!editing) return;
    setError(null);
    setBusy(true);
    try {
      const body = editForm.body();
      await api.patch(`/hr/employees/${editing.id}`, body);
      setEditing(null);
      setNote(`${t("تم تحديث «")}${editing.full_name}${t("»؛ أي تغيير في الإدارة أو المسمى أو الراتب أو الحالة سُجّل في السجل الوظيفي.")}`);
      refreshAll();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const doDelete = async (emp: HrEmployee) => {
    setError(null);
    setBusy(true);
    try {
      await api.del(`/hr/employees/${emp.id}`);
      setConfirmDel(null);
      setNote(`${t("تم حذف ملف الموظف «")}${emp.full_name}${t("» ومرفقاته وعقوده.")}`);
      refreshAll();
    } catch (err) {
      setConfirmDel(null);
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const chip = (label: string, value: number, color: string) => (
    <div className="card" style={{ padding: "10px 16px", display: "flex", gap: 10, alignItems: "center" }}>
      <span style={{ fontWeight: 700, fontSize: 20, color }}>{value}</span>
      <span className="muted" style={{ fontSize: 13 }}>{label}</span>
    </div>
  );

  return (
    <>
      <PageHeader title={t("hr.employeesTitle")}>
        <button className="btn btn-primary" onClick={() => { setError(null); setOpenAdd(true); }}>
          {"+ "}{t("إضافة موظف")}
        </button>
      </PageHeader>

      <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginBottom: 14 }}>
        {chip(t("إجمالي الموظفين"), (summary.data ?? { total: 0, active: 0, probation: 0, suspended: 0, terminated: 0, expiring_documents: 0 }).total, "var(--primary, #2563eb)")}
        {chip(STATUS.active, (summary.data?.active ?? 0), "#15803d")}
        {chip(STATUS.probation, (summary.data?.probation ?? 0), "#b45309")}
        {chip(STATUS.suspended, (summary.data?.suspended ?? 0), "#b91c1c")}
        {chip(STATUS.terminated, (summary.data?.terminated ?? 0), "#6b7280")}
        {chip(t("مستندات منتهية"), (summary.data?.expiring_documents ?? 0), "#b91c1c")}
      </div>

      <div className="toolbar page-actions" style={{ marginBottom: 14, display: "flex", gap: 8, flexWrap: "wrap" }}>
        <input placeholder={t("ابحث بالاسم أو الكود أو الهاتف أو الرقم القومي…")} value={search} onChange={(e) => setSearch(e.target.value)} style={{ minWidth: 260 }} />
        <select value={statusF} onChange={(e) => setStatusF(e.target.value)}>
          <option value="">{t("كل الحالات")}</option>
          {Object.entries(STATUS).map(([k, v]) => (<option key={k} value={k}>{v}</option>))}
        </select>
        <select value={deptF} onChange={(e) => setDeptF(e.target.value)}>
          <option value="">{t("كل الإدارات")}</option>
          {(departments.data ?? []).map((d) => (<option key={d.id} value={d.id}>{d.name}</option>))}
        </select>
      </div>

      <Alert>{list.error}</Alert>
      {error && <Alert>{error}</Alert>}
      {note && (
        <div style={{ marginBottom: 10, padding: "8px 12px", borderRadius: 8, fontSize: 13, background: "var(--ok-bg)", color: "var(--ok)" }}>
          {note}
        </div>
      )}

      <div className="card table-wrap">
        {list.loading && !list.data ? (
          <Loading />
        ) : (list.data ?? []).length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>{t("الكود")}</th>
                <th>{t("الاسم")}</th>
                <th>{t("الإدارة / المسمى")}</th>
                <th>{t("الفرع")}</th>
                <th>{t("المباشرة")}</th>
                {canViewSalary && <th className="num">{t("الراتب الأساسي")}</th>}
                <th>{t("الحالة")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {(list.data ?? []).map((e) => (
                <tr key={e.id} style={e.is_active ? undefined : { opacity: 0.55 }}>
                  <td className="num-center" dir="ltr">{e.code}</td>
                  <td><strong>{e.full_name}</strong></td>
                  <td>{e.department_name ?? "—"}{e.job_title_name ? <span className="muted"> · {e.job_title_name}</span> : null}</td>
                  <td>{e.branch_name ?? "—"}</td>
                  <td>{e.hire_date}</td>
                  {canViewSalary && <td className="num">{e.basic_salary ? money(e.basic_salary) : "—"}</td>}
                  <td><StatusBadgeHr status={e.status} /></td>
                  <td className="actions">
                    <button className="btn btn-sm" style={{ color: "#0d47a1", borderColor: "#0d47a1" }} onClick={() => navigate(`/hr/employees/${e.id}`)}>
                      📄 {t("الملف")}
                    </button>{" "}
                    <button className="btn-edit" onClick={() => { setEditing(e); setError(null); }}>{t("تعديل")}</button>{" "}
                    <button
                      className="btn-delete"
                     
                      onClick={() => setConfirmDel(e)}
                    >
                      {t("حذف")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{search || statusF || deptF ? t("لا توجد نتائج مطابقة.") : t("لا يوجد موظفون — اضغط «إضافة موظف» للبدء.")}</Empty>
        )}
      </div>
      {list.pages > 1 && (
        <div className="pager" style={{ display: "flex", gap: 10, alignItems: "center", justifyContent: "center", padding: 12 }}>
          <button className="btn btn-sm" disabled={list.page <= 1} onClick={() => list.setPage(list.page - 1)}>{t("السابق")}</button>
          <span className="muted">{t("صفحة")} {list.page} / {list.pages} · {list.total}</span>
          <button className="btn btn-sm" disabled={list.page >= list.pages} onClick={() => list.setPage(list.page + 1)}>{t("التالي")}</button>
        </div>
      )}

      {openAdd && (
        <Modal title={t("إضافة موظف")} onClose={() => setOpenAdd(false)} wide>
          <form onSubmit={submitAdd}>
            <Alert>{error}</Alert>
            {addForm.form}
            <div className="form-actions" style={{ marginTop: 14 }}>
              <button type="submit" className="btn btn-primary" disabled={busy || !addForm.f.full_name.trim()}>
                {busy ? t("جارٍ الحفظ…") : t("إنشاء ملف الموظف")}
              </button>
              <button type="button" className="btn" onClick={() => setOpenAdd(false)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}

      {editing && (
        <Modal title={`${t("تعديل الموظف — ")}${editing.full_name}`} onClose={() => setEditing(null)} wide>
          <form onSubmit={submitEdit}>
            <Alert>{error}</Alert>
            {editForm.form}
            <p className="muted" style={{ fontSize: 13, margin: "6px 0 0" }}>
              {t("الكود: ")}{editing.code}{t(" — لا يتغير بعد الإنشاء. تغيير الحالة إلى «منتهي الخدمة» يسجّل تاريخ الإنهاء تلقائيًا.")}
            </p>
            <div className="form-actions" style={{ marginTop: 14 }}>
              <button type="submit" className="btn btn-primary" disabled={busy}>
                {busy ? t("جارٍ الحفظ…") : t("حفظ التعديلات")}
              </button>
              <button type="button" className="btn" onClick={() => setEditing(null)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}

      {confirmDel && (
        <Modal title={`${t("حذف الموظف — ")}${confirmDel.full_name}`} onClose={() => setConfirmDel(null)}>
          <p style={{ margin: "0 0 6px" }}>
            {t("سيُحذف ملف الموظف ")}<strong>{confirmDel.full_name}</strong>{t(" (")}{confirmDel.code}{t(") مع عقوده ومستنداته وسجل تحركاته نهائيًا. لا يمكن الرجوع.")}
          </p>
          <div className="form-actions" style={{ marginTop: 14 }}>
            <button
              className="btn-delete"
              disabled={busy}
              onClick={() => void doDelete(confirmDel)}
            >
              {busy ? t("جارٍ الحذف…") : t("نعم، حذف")}
            </button>
            <button type="button" className="btn" onClick={() => setConfirmDel(null)}>{t("إلغاء")}</button>
          </div>
        </Modal>
      )}
    </>
  );
}

/** ملف الموظف: نظرة عامة + العقود + المستندات + السجل الوظيفي. */
export function HrEmployeeProfile() {
  const { id } = useParams();
  const { t } = useI18n();
  const { can } = useAuth();
  const canViewSalary = can("hr.employee.salary_view");
  const canViewBank = can("hr.employee.bank_view");
  const detail = useFetch(() => api.get<HrEmployeeDetail>(`/hr/employees/${id}`), `hr-emp-${id}`);
  const departments = useFetch(() => api.get<Department[]>("/company/departments"), "hr-departments");
  const titles = useFetch(() => api.get<HrJobTitle[]>("/hr/job-titles"), "hr-titles");

  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  if (detail.error) return <Alert>{detail.error}</Alert>;
  if (detail.loading || !detail.data) return <Loading />;
  const emp = detail.data;

  const after = (message: string) => {
    detail.reload();
    setNote(message);
  };

  return (
    <>
      <PageHeader title={`${emp.full_name} — ${emp.code}`}>
        <StatusBadgeHr status={emp.status} />
      </PageHeader>

      <Alert>{error}</Alert>
      {note && (
        <div style={{ marginBottom: 10, padding: "8px 12px", borderRadius: 8, fontSize: 13, background: "var(--ok-bg)", color: "var(--ok)" }}>
          {note}
        </div>
      )}

      <div className="card" style={{ marginBottom: 14 }}>
        <div className="form-grid" style={{ padding: 14 }}>
          <Field label={t("الإدارة")}><input disabled value={emp.department_name ?? "—"} /></Field>
          <Field label={t("المسمى الوظيفي")}><input disabled value={emp.job_title_name ?? "—"} /></Field>
          <Field label={t("الفرع")}><input disabled value={emp.branch_name ?? "—"} /></Field>
          <Field label={t("المدير المباشر")}><input disabled value={emp.manager_name ?? "—"} /></Field>
          <Field label={t("تاريخ المباشرة")}><input disabled value={emp.hire_date} /></Field>
          {canViewSalary && <Field label={t("الراتب الأساسي")}><input disabled value={emp.basic_salary ? money(emp.basic_salary) : "—"} /></Field>}
          {canViewBank && emp.bank_account && <Field label={t("حساب البنك")}><input dir="ltr" disabled value={emp.bank_account} /></Field>}
          <Field label={t("الهاتف")}><input disabled value={emp.phone ?? "—"} /></Field>
          <Field label={t("البريد الإلكتروني")}><input disabled value={emp.email ?? "—"} /></Field>
          <Field label={t("الرقم القومي / الهوية")}><input disabled value={emp.national_id ?? "—"} /></Field>
          <Field label={t("الجنسية")}><input disabled value={emp.nationality ?? "—"} /></Field>
          <Field label={t("تاريخ الإنهاء")}><input disabled value={emp.terminated_at ?? "—"} /></Field>
          <Field label={t("ملاحظات")}><input disabled value={emp.notes ?? "—"} /></Field>
        </div>
      </div>

      <ContractsCard emp={emp} onDone={(m) => after(m)} setError={setError} />
      <DocumentsCard emp={emp} onDone={(m) => after(m)} setError={setError} />
      <MovesCard emp={emp} departments={departments.data ?? []} titles={titles.data ?? []} onDone={(m) => after(m)} setError={setError} />
    </>
  );
}

function ContractsCard({ emp, onDone, setError }: { emp: HrEmployeeDetail; onDone: (message: string) => void; setError: (e: string | null) => void }) {
  const { can } = useAuth();
  const canViewSalary = can("hr.employee.salary_view");
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<HrContract | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [f, setF] = useState({ kind: "unlimited", start_date: new Date().toISOString().slice(0, 10), end_date: "", basic_salary: "", notes: "" });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setErr(null);
    setBusy(true);
    const body = {
      kind: f.kind,
      start_date: f.start_date || undefined,
      end_date: f.end_date || null,
      basic_salary: f.basic_salary === "" ? null : f.basic_salary,
      notes: f.notes.trim() || null,
    };
    try {
      if (editing) {
        await api.patch(`/hr/contracts/${editing.id}`, body);
        onDone(`${t("تم تحديث العقد.")}`);
      } else {
        await api.post(`/hr/employees/${emp.id}/contracts`, body);
        onDone(`${t("تم إنشاء عقد جديد وتعطيل العقود النشطة السابقة تلقائيًا.")}`);
      }
      setOpen(false);
      setEditing(null);
    } catch (r) {
      setErr((r as Error).message);
      setError((r as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="card" style={{ marginBottom: 14 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "10px 14px", borderBottom: "1px solid var(--border, #e2e8f0)" }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>📑 {t("عقود العمل")}</h2>
          <button className="btn btn-sm btn-primary" onClick={() => { setEditing(null); setF({ kind: "unlimited", start_date: new Date().toISOString().slice(0, 10), end_date: "", basic_salary: emp.basic_salary ?? "", notes: "" }); setOpen(true); }}>
            {"+ "}{t("عقد جديد")}
          </button>
        </div>
        <div className="table-wrap">
          {emp.contracts.length > 0 ? (
            <table>
              <thead>
                <tr>
                  <th>{t("الكود")}</th>
                  <th>{t("النوع")}</th>
                  <th>{t("من")}</th>
                  <th>{t("إلى")}</th>
                  {canViewSalary && <th className="num">{t("الراتب")}</th>}
                  <th>{t("الحالة")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {emp.contracts.map((c) => (
                  <tr key={c.id}>
                    <td dir="ltr" className="num-center">{c.code}</td>
                    <td>{CONTRACT_KIND[c.kind]}</td>
                    <td>{c.start_date}</td>
                    <td>{c.end_date ?? "—"}</td>
                    {canViewSalary && <td className="num">{c.basic_salary ? money(c.basic_salary) : "—"}</td>}
                    <td><span className={`badge ${c.status === "active" ? "badge-confirmed" : c.status === "expired" ? "badge-draft" : "badge-off"}`}>{c.status === "active" ? t("ساري") : c.status === "expired" ? t("منتهي بالمدة") : t("مُنهي")}</span></td>
                    <td className="actions">
                      <button className="btn-edit" onClick={() => { setF({ kind: c.kind, start_date: c.start_date, end_date: c.end_date ?? "", basic_salary: c.basic_salary ?? "", notes: c.notes ?? "" }); setEditing(c); setOpen(true); }}>{t("تعديل")}</button>{" "}
                      <button
                        className="btn-delete"
                       
                        onClick={async () => { try { await api.del(`/hr/contracts/${c.id}`); onDone(t("تم حذف العقد.")); } catch (r) { setError((r as Error).message); } }}
                      >
                        {t("حذف")}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty>{t("لا توجد عقود بعد.")}</Empty>
          )}
        </div>
      </div>

      {open && (
        <Modal title={editing ? `${t("تعديل عقد ")}${editing.code}` : t("عقد جديد")} onClose={() => setOpen(false)} wide>
          <form onSubmit={submit}>
            <Alert>{err}</Alert>
            <div className="form-grid">
              <Field label={t("نوع العقد")}>
                <select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
                  {Object.entries(CONTRACT_KIND).map(([k, v]) => (<option key={k} value={k}>{v}</option>))}
                </select>
              </Field>
              <Field label={t("تاريخ البداية")}>
                <input type="date" value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value })} />
              </Field>
              <Field label={t("تاريخ النهاية")} hint={t("إلزامي لعقود المدة المحددة/المؤقت/الجزئي")}>
                <input type="date" value={f.end_date} onChange={(e) => setF({ ...f, end_date: e.target.value })} />
              </Field>
              <Field label={t("الراتب الأساسي")}>
                <input dir="ltr" inputMode="decimal" value={f.basic_salary} onChange={(e) => setF({ ...f, basic_salary: e.target.value.replace(/[^0-9.]/g, "") })} />
              </Field>
              <Field label={t("ملاحظات")}>
                <input value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} />
              </Field>
            </div>
            <div className="form-actions" style={{ marginTop: 14 }}>
              <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? t("جارٍ الحفظ…") : t("حفظ")}</button>
              <button type="button" className="btn" onClick={() => setOpen(false)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}

function DocumentsCard({ emp, onDone, setError }: { emp: HrEmployeeDetail; onDone: (message: string) => void; setError: (e: string | null) => void }) {
  const { t } = useI18n();
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState({ title: "", doc_type: "other", issue_date: "", expiry_date: "", notes: "" });
  const [file, setFile] = useState<File | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!file && !f.title.trim()) return;
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("title", f.title.trim());
      fd.append("doc_type", f.doc_type);
      if (f.issue_date) fd.append("issue_date", f.issue_date);
      if (f.expiry_date) fd.append("expiry_date", f.expiry_date);
      if (f.notes.trim()) fd.append("notes", f.notes.trim());
      if (file) fd.append("file", file);
      await api.uploadForm(`/hr/employees/${emp.id}/documents`, fd);
      setF({ title: "", doc_type: "other", issue_date: "", expiry_date: "", notes: "" });
      setFile(null);
      onDone(t("تم إضافة المستند."));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const expired = (d: string | null) => d !== null && d <= new Date().toISOString().slice(0, 10);

  return (
    <>
      <div className="card" style={{ marginBottom: 14 }}>
        <div style={{ padding: "10px 14px", borderBottom: "1px solid var(--border, #e2e8f0)" }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>🗂️ {t("مستندات الموظف")}</h2>
        </div>
        <div className="table-wrap">
          {emp.documents.length > 0 ? (
            <table>
              <thead>
                <tr>
                  <th>{t("العنوان")}</th>
                  <th>{t("النوع")}</th>
                  <th>{t("تاريخ الإصدار")}</th>
                  <th>{t("تاريخ الانتهاء")}</th>
                  <th>{t("الملف")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {emp.documents.map((d) => (
                  <tr key={d.id}>
                    <td>{d.title}</td>
                    <td>{DOC_TYPE[d.doc_type]}</td>
                    <td>{d.issue_date ?? "—"}</td>
                    <td style={expired(d.expiry_date) ? { color: "var(--danger)", fontWeight: 700 } : undefined}>
                      {d.expiry_date ?? "—"}{expired(d.expiry_date) ? ` ${t("(منتهي)")}` : ""}
                    </td>
                    <td>{d.has_file ? `📎 ${d.file_name ?? t("مرفق")}` : "—"}</td>
                    <td className="actions">
                      {d.has_file && (
                        <button className="btn btn-sm" onClick={() => void api.download(`/hr/documents/${d.id}/file`, d.file_name ?? "document")}>
                          ⬇️ {t("تنزيل")}
                        </button>
                      )}{" "}
                      <button
                        className="btn-delete"
                       
                        onClick={async () => { try { await api.del(`/hr/documents/${d.id}`); onDone(t("تم حذف المستند.")); } catch (err) { setError((err as Error).message); } }}
                      >
                        {t("حذف")}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty>{t("لا توجد مستندات.")}</Empty>
          )}
        </div>
        <form onSubmit={submit} style={{ padding: 14, borderTop: "1px solid var(--border, #e2e8f0)" }}>
          <div className="form-grid">
            <Field label={t("عنوان المستند*")}>
              <input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} required maxLength={200} />
            </Field>
            <Field label={t("النوع")}>
              <select value={f.doc_type} onChange={(e) => setF({ ...f, doc_type: e.target.value })}>
                {Object.entries(DOC_TYPE).map(([k, v]) => (<option key={k} value={k}>{v}</option>))}
              </select>
            </Field>
            <Field label={t("تاريخ الإصدار")}>
              <input type="date" value={f.issue_date} onChange={(e) => setF({ ...f, issue_date: e.target.value })} />
            </Field>
            <Field label={t("تاريخ الانتهاء")} hint={t("يُستخدم لتنبيهات التجديد")}>
              <input type="date" value={f.expiry_date} onChange={(e) => setF({ ...f, expiry_date: e.target.value })} />
            </Field>
            <Field label={t("ملف (اختياري — ≤10MB)")}>
              <input type="file" accept=".pdf,.png,.jpeg,.jpg,.webp,.gif,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.txt" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            </Field>
            <Field label={t("ملاحظات")}>
              <input value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} />
            </Field>
          </div>
          <div className="form-actions" style={{ marginTop: 10 }}>
            <button type="submit" className="btn btn-primary" disabled={busy || !f.title.trim()}>{busy ? t("جارٍ الإضافة…") : t("إضافة مستند")}</button>
          </div>
        </form>
      </div>
    </>
  );
}

function MovesCard({
  emp,
  departments,
  titles,
  onDone,
  setError,
}: {
  emp: HrEmployeeDetail;
  departments: Department[];
  titles: HrJobTitle[];
  onDone: (message: string) => void;
  setError: (e: string | null) => void;
}) {
  const { t } = useI18n();
  const busyState = useState(false);
  const busy = busyState[0];
  const setBusy = busyState[1];
  const today = new Date().toISOString().slice(0, 10);
  const [f, setF] = useState({ move_type: "transfer", effective_date: today, to_department_id: "", to_job_title_id: "", to_salary: "", new_status: "", reason: "" });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const body = {
        move_type: f.move_type,
        effective_date: f.effective_date || undefined,
        to_department_id: f.to_department_id === "" ? null : Number(f.to_department_id),
        to_job_title_id: f.to_job_title_id === "" ? null : Number(f.to_job_title_id),
        to_salary: f.to_salary === "" ? null : f.to_salary,
        new_status: f.new_status === "" ? null : f.new_status,
        reason: f.reason.trim() || null,
      };
      await api.post(`/hr/employees/${emp.id}/moves`, body);
      setF({ move_type: "transfer", effective_date: today, to_department_id: "", to_job_title_id: "", to_salary: "", new_status: "", reason: "" });
      onDone(t("تم تسجيل التحرك الوظيفي وتطبيقه على ملف الموظف."));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="card" style={{ marginBottom: 14 }}>
        <div style={{ padding: "10px 14px", borderBottom: "1px solid var(--border, #e2e8f0)" }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>📋 {t("السجل الوظيفي (ترقيات ونقل وإنهاء)")}</h2>
        </div>
        <div className="table-wrap">
          {emp.moves.length > 0 ? (
            <table>
              <thead>
                <tr>
                  <th>{t("التاريخ")}</th>
                  <th>{t("النوع")}</th>
                  <th>{t("التغييرات")}</th>
                  <th>{t("السبب")}</th>
                  <th>{t("أُنشئ في")}</th>
                </tr>
              </thead>
              <tbody>
                {emp.moves.map((m) => (
                  <tr key={m.id}>
                    <td>{m.effective_date}</td>
                    <td><span className="badge badge-draft">{MOVE_TYPE[m.move_type]}</span></td>
                    <td>
                      {m.to_department_name ?? ""}{m.to_job_title_name ? ` · ${m.to_job_title_name}` : ""}
                      {m.from_salary !== m.to_salary && m.to_salary !== null ? (
                        <span> · {money(m.from_salary ?? "0")} ← <strong>{money(m.to_salary)}</strong></span>
                      ) : null}
                    </td>
                    <td>{m.reason ?? "—"}</td>
                    <td>{dateTime(m.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty>{t("لا توجد تحركات وظيفية.")}</Empty>
          )}
        </div>
        <form onSubmit={submit} style={{ padding: 14, borderTop: "1px solid var(--border, #e2e8f0)" }}>
          <div className="form-grid">
            <Field label={t("نوع التحرك*")}>
              <select value={f.move_type} onChange={(e) => setF({ ...f, move_type: e.target.value, new_status: e.target.value === "termination" ? "terminated" : f.new_status })}>
                {Object.entries(MOVE_TYPE).map(([k, v]) => (<option key={k} value={k}>{v}</option>))}
              </select>
            </Field>
            <Field label={t("تاريخ التنفيذ")}>
              <input type="date" value={f.effective_date} onChange={(e) => setF({ ...f, effective_date: e.target.value })} />
            </Field>
            <Field label={t("الإدارة الجديدة")}>
              <select value={f.to_department_id} onChange={(e) => setF({ ...f, to_department_id: e.target.value })}>
                <option value="">{t("بدون تغيير")}</option>
                {departments.map((d) => (<option key={d.id} value={d.id}>{d.name}</option>))}
              </select>
            </Field>
            <Field label={t("المسمى الجديد")}>
              <select value={f.to_job_title_id} onChange={(e) => setF({ ...f, to_job_title_id: e.target.value })}>
                <option value="">{t("بدون تغيير")}</option>
                {titles.filter((x) => x.is_active).map((x) => (<option key={x.id} value={x.id}>{x.name}</option>))}
              </select>
            </Field>
            <Field label={t("الراتب الجديد")}>
              <input dir="ltr" inputMode="decimal" value={f.to_salary} onChange={(e) => setF({ ...f, to_salary: e.target.value.replace(/[^0-9.]/g, "") })} placeholder={t("بدون تغيير")} />
            </Field>
            <Field label={t("الحالة الجديدة")}>
              <select value={f.new_status} onChange={(e) => setF({ ...f, new_status: e.target.value })}>
                <option value="">{t("بدون تغيير")}</option>
                {Object.entries(STATUS).map(([k, v]) => (<option key={k} value={k}>{v}</option>))}
              </select>
            </Field>
            <Field label={t("السبب")}>
              <input value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />
            </Field>
          </div>
          <div className="form-actions" style={{ marginTop: 10 }}>
            <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? t("جارٍ التسجيل…") : t("تسجيل التحرك")}</button>
          </div>
        </form>
      </div>
    </>
  );
}
