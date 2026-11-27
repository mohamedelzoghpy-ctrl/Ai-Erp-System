/** HR — الحضور والانصراف + استيراد البصمة + مطالبات التصحيح
 *  (مقسّم من HR.tsx الأحادي — تدقيق 2026-11-18). */
import { useState, type FormEvent } from "react";
import { toast } from "../../toast";
import { api } from "../../api";
import { useAction, useFetch, usePagedList } from "../../hooks";
import { useI18n } from "../../i18n";
import type { HrAttendance, HrAttendanceCorrection, HrEmployee } from "../../types";
import { Alert, Empty, Field, Loading, Lookup, Modal, PageHeader, Pager } from "../../ui";
import { ATT_STATUS } from "./shared";

/** مطالبات تصحيح الحضور من الموظفين — المدير يعتمدها أو يرفضها. */
function AttendanceCorrectionsCard({ setError }: { setError: (e: string | null) => void }) {
  const { t } = useI18n();
  const list = useFetch(() => api.get<HrAttendanceCorrection[]>("/hr/attendance-corrections?correction_status=pending"), "hr-corr-pending");
  const [busy, setBusy] = useState(false);

  const decide = async (id: number, kind: "approve" | "reject") => {
    setBusy(true);
    setError(null);
    try {
      if (kind === "approve") {
        await api.post(`/hr/attendance-corrections/${id}/approve`, { decision_note: null });
        list.reload();
      } else {
        await api.post(`/hr/attendance-corrections/${id}/reject`, { decision_note: null });
        list.reload();
      }
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  const rows = list.data ?? [];
  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div style={{ padding: "10px 14px", borderBottom: "1px solid var(--border, #e2e8f0)" }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>🔧 {t("مطالبات تصحيح الحضور")}</h2>
        <span className="muted" style={{ fontSize: 13 }}>
          {rows.length > 0 ? `⏳ ${rows.length} ${t("طلب معلّق")}` : t("لا مطالبات معلّقة")}
        </span>
      </div>
      <div className="table-wrap">
        {rows.length > 0 ? (
          <table>
            <thead>
              <tr><th>{t("اليوم")}</th><th>{t("الموظف")}</th><th>{t("مطلوب")}</th><th>{t("السبب")}</th><th /></tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.id}>
                  <td>{c.work_date}</td>
                  <td>{c.employee_name} <span className="muted">({c.employee_code})</span></td>
                  <td dir="ltr">{c.requested_check_in ?? "—"} → {c.requested_check_out ?? "—"}</td>
                  <td>{c.reason}</td>
                  <td className="actions">
                    <button className="btn btn-sm" disabled={busy} style={{ color: "#15803d", borderColor: "#15803d" }} onClick={() => void decide(c.id, "approve")}>✓ {t("اعتماد")}</button>{" "}
                    <button className="btn btn-sm" disabled={busy} style={{ color: "var(--danger)", borderColor: "var(--danger)" }} onClick={() => void decide(c.id, "reject")}>✕ {t("رفض")}</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{t("لا مطالبات معلّقة الآن — ستظهر هنا على أكثرها حداثة.")}</Empty>
        )}
      </div>
    </div>
  );
}

/** استيراد حضور من جهاز البصمة — لصق CSV: كود الموظف، التاريخ، الدخول، الخروج، الحالة.
 * تدفق خطوتين: فحص (dry_run بلا كتابة) يعرض العدّاد والأخطاء والتكرار، ثم تأكيد يطبّق. */
function AttendanceImportCard() {
  const { t } = useI18n();
  const [text, setText] = useState("");
  const { busy, error, run } = useAction();
  const [check, setCheck] = useState<{ created: number; updated: number; duplicates: number; errors: string[] } | null>(null);
  const [result, setResult] = useState<{ created: number; updated: number; duplicates: number; errors: string[] } | null>(null);

  const parse = (): { employee_code: string; work_date: string; check_in: string | null; check_out: string | null; status: string | null }[] => {
    const rows: { employee_code: string; work_date: string; check_in: string | null; check_out: string | null; status: string | null }[] = [];
    for (const line of text.split(/\n+/)) {
      const cells = line.split(/[,\t;]+/).map((c) => c.trim());
      if (!cells[0] || !cells[1] || /^(كود|code|employee)/i.test(cells[0])) continue; // تخطي العنوان
      rows.push({ employee_code: cells[0], work_date: cells[1], check_in: cells[2] || null, check_out: cells[3] || null, status: cells[4] || null });
    }
    return rows;
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const rows = parse();
    setCheck(null);
    setResult(null);
    if (rows.length === 0) { setCheck({ created: 0, updated: 0, duplicates: 0, errors: [t("لا صفوف صالحة — تأكد من التنسيق")] }); return; }
    void run(async () => {
      const out = await api.post<{ created: number; updated: number; duplicates: number; errors: string[]; preview: boolean }>("/hr/attendance/import", { rows, dry_run: true });
      setCheck(out);
    });
  };

  const confirmApply = () => {
    const rows = parse();
    if (rows.length === 0) return;
    void run(async () => {
      const out = await api.post<{ created: number; updated: number; duplicates: number; errors: string[]; preview: boolean }>("/hr/attendance/import", { rows, dry_run: false });
      setResult(out);
      setCheck(null);
      setText("");
    });
  };

  const [devices, setDevices] = useState<any[]>([]);
  const [loadingDevices, setLoadingDevices] = useState(false);
  const [showDeviceModal, setShowDeviceModal] = useState(false);
  const [devForm, setDevForm] = useState({ name: "جهاز البصمة الرئيسي", ip_address: "192.168.1.201", port: 4370, device_model: "ZKTeco K40" });
  const [syncStatus, setSyncStatus] = useState<string | null>(null);

  const loadDevices = async () => {
    setLoadingDevices(true);
    try {
      const data = await api.get<any[]>("/hr/biometric-devices");
      setDevices(data);
    } catch { /* ignore */ }
    finally { setLoadingDevices(false); }
  };

  const handleCreateDevice = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await api.post("/hr/biometric-devices", devForm);
      setShowDeviceModal(false);
      await loadDevices();
      toast("تم تسجيل جهاز البصمة بنجاح");
    } catch (err) { toast((err as Error).message, "error"); }
  };

  const handlePing = async (id: number) => {
    try {
      const res: any = await api.post(`/hr/biometric-devices/${id}/ping`);
      toast(`حالة الاتصال بالجهاز: ${res.status === "online" ? "متصل (Online) ✓" : "غير متصل (Offline) ✕"}`);
      await loadDevices();
    } catch (err) { toast((err as Error).message, "error"); }
  };

  const handleSimulateSync = async (devId: number) => {
    const code = window.prompt("أدخل كود الموظف لمحاكاة حركة البصمة (مثال: EMP-1):", "EMP-1");
    if (!code) return;
    try {
      const nowStr = new Date().toISOString();
      const res: any = await api.post("/hr/biometric-devices/push-punches", {
        device_id: devId,
        punches: [{ employee_code: code.trim(), timestamp: nowStr, punch_type: "auto" }],
      });
      setSyncStatus(`تمت المزامنة: استلام ${res.total_received} حركة · تم مطابقة ${res.matched_punches} · تم تحديث الحضور!`);
      // إشعار اكتمال المزامنة الحية
    } catch (err) { toast((err as Error).message, "error"); }
  };

  return (
    <div className="card card-pad" style={{ marginBottom: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10, flexWrap: "wrap", gap: 8 }}>
        <h3 style={{ margin: 0, fontSize: 15 }}>📡 {t("أجهزة البصمة وتكامل ZKTeco")}</h3>
        <div style={{ display: "flex", gap: 8 }}>
          <button type="button" className="btn btn-sm" onClick={() => void loadDevices()}>
            {loadingDevices ? "..." : "🔄 فحص الأجهزة المسجلة"}
          </button>
          <button type="button" className="btn btn-sm btn-primary" onClick={() => { setShowDeviceModal(true); void loadDevices(); }}>
            + إضافة جهاز بصمة
          </button>
        </div>
      </div>

      {devices.length > 0 && (
        <div style={{ marginBottom: 14, background: "rgba(0,0,0,0.02)", padding: 10, borderRadius: 8 }}>
          <table style={{ width: "100%", fontSize: 13 }}>
            <thead>
              <tr>
                <th>اسم الجهاز</th>
                <th>الموديل</th>
                <th>عنوان IP : المنفذ</th>
                <th>الحالة</th>
                <th>إجراءات</th>
              </tr>
            </thead>
            <tbody>
              {devices.map((d) => (
                <tr key={d.id}>
                  <td><strong>{d.name}</strong></td>
                  <td>{d.device_model || "ZKTeco"}</td>
                  <td dir="ltr">{d.ip_address}:{d.port}</td>
                  <td>
                    <span style={{
                      padding: "2px 6px",
                      borderRadius: 4,
                      fontSize: 11,
                      fontWeight: 600,
                      background: d.last_status === "online" ? "#dcfce7" : d.last_status === "offline" ? "#fee2e2" : "#f1f5f9",
                      color: d.last_status === "online" ? "#166534" : d.last_status === "offline" ? "#991b1b" : "#475569",
                    }}>
                      {d.last_status === "online" ? "متصل Online" : d.last_status === "offline" ? "غير متصل Offline" : "جاهز للربط"}
                    </span>
                  </td>
                  <td>
                    <button type="button" className="btn btn-sm" onClick={() => handlePing(d.id)}>فحص الاتصال Ping</button>{" "}
                    <button type="button" className="btn btn-sm btn-primary" onClick={() => handleSimulateSync(d.id)}>محاكاة مزامنة بصمة</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {syncStatus && <Alert kind="info">{syncStatus}</Alert>}

      {showDeviceModal && (
        <Modal title="تسجيل جهاز بصمة جديد" onClose={() => setShowDeviceModal(false)}>
          <form onSubmit={handleCreateDevice} className="form-grid">
            <Field label="اسم الجهاز">
              <input value={devForm.name} onChange={(e) => setDevForm({ ...devForm, name: e.target.value })} required />
            </Field>
            <Field label="موديل الجهاز">
              <input value={devForm.device_model} onChange={(e) => setDevForm({ ...devForm, device_model: e.target.value })} placeholder="مثال: ZKTeco K40 / F18 / uFace" />
            </Field>
            <Field label="عنوان IP الخاص بالجهاز على الشبكة (LAN IP)">
              <input dir="ltr" value={devForm.ip_address} onChange={(e) => setDevForm({ ...devForm, ip_address: e.target.value })} placeholder="192.168.1.201" required />
            </Field>
            <Field label="منفذ الاتصال (Port)">
              <input dir="ltr" type="number" value={devForm.port} onChange={(e) => setDevForm({ ...devForm, port: Number(e.target.value) })} required />
            </Field>
            <div className="form-actions" style={{ marginTop: 12 }}>
              <button type="submit" className="btn btn-primary">حفظ الجهاز</button>
              <button type="button" className="btn" onClick={() => setShowDeviceModal(false)}>إلغاء</button>
            </div>
          </form>
        </Modal>
      )}

      <hr style={{ margin: "14px 0", border: 0, borderTop: "1px dashed #e2e8f0" }} />

      <p className="muted" style={{ margin: "0 0 8px", fontSize: 12.5 }} dir="rtl">
        {t("الصق صفوفًا بصيغة CSV: كود الموظف، التاريخ (YYYY-MM-DD)، الدخول، الخروج، الحالة (اختياري)")}. {t("الصف الموجود يُحدَّث والمفقود يُنشأ بمصدر بصمة.")}
      </p>
      {error && <Alert kind="error">{error}</Alert>}
      {result && (
        <Alert kind={result.errors.length ? "error" : "info"}>
          ✅ {t("جديد")}: {result.created} · {t("محدّث")}: {result.updated}
          {result.duplicates > 0 && <> · ⚠️ {t("مكرر داخل الطلب")}: {result.duplicates}</>}
          {result.errors.length > 0 && <div>{result.errors.join(" · ")}</div>}
        </Alert>
      )}
      {check && (
        <Alert kind={check.errors.length ? "error" : "info"}>
          🔍 {t("فحص بدون تسجيل")} — ✅ {t("جديد")}: {check.created} · {t("محدّث")}: {check.updated}
          {check.duplicates > 0 && <> · ⚠️ {t("مكرر داخل الطلب")}: {check.duplicates} {t("(يُطبَّق أول سطر)")}</>}
          {check.errors.length > 0 && <div>{check.errors.join(" · ")}</div>}
          {check.created + check.updated > 0 && (
            <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
              <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={confirmApply}>
                {busy ? "…" : t("تأكيد الاستيراد")}
              </button>
              <button type="button" className="btn btn-sm" disabled={busy} onClick={() => setCheck(null)}>{t("تعديل البيانات")}</button>
            </div>
          )}
        </Alert>
      )}
      <form onSubmit={submit}>
        <textarea
          dir="ltr"
          rows={6}
          style={{ width: "100%", fontFamily: "monospace", fontSize: 12.5 }}
          placeholder={"EG-1,2026-11-10,08:00,16:00\nEG-2,2026-11-10,08:30,16:30,late"}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <div className="form-actions" style={{ marginTop: 8 }}>
          <button type="submit" className="btn btn-primary" disabled={busy || !text.trim()}>
            {busy && !check && !result ? t("… جارٍ الفحص") : t("فحص قبل الاستيراد")}
          </button>
        </div>
      </form>
    </div>
  );
}

/** صفحة الحضور والانصراف: تصفية بالموظف/التاريخ/الحالة + تسجيل وتعديل وحذف. */
export function HrAttendancePage() {
  const { t } = useI18n();
  const today = new Date().toISOString().slice(0, 10);
  const [emp, setEmp] = useState<HrEmployee | null>(null);
  const [statusF, setStatusF] = useState("");
  const [dateF, setDateF] = useState("");
  const list = usePagedList<HrAttendance>("/hr/attendance", {
    employee_id: emp?.id ?? undefined,
    attendance_status: statusF || undefined,
    work_date: dateF || undefined,
  });

  const [openAdd, setOpenAdd] = useState(false);
  const [editing, setEditing] = useState<HrAttendance | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [f, setF] = useState({ employee: null as HrEmployee | null, date: today, status: "present", check_in: "", check_out: "", notes: "" });
  const [ef, setEf] = useState({ status: "present", check_in: "", check_out: "", notes: "" });

  const submitAdd = async (e: FormEvent) => {
    e.preventDefault();
    if (!f.employee) return;
    setBusy(true);
    setError(null);
    try {
      await api.post("/hr/attendance", {
        employee_id: f.employee.id,
        work_date: f.date,
        status: f.status,
        check_in: f.check_in || null,
        check_out: f.check_out || null,
        notes: f.notes.trim() || null,
      });
      setOpenAdd(false);
      setF({ employee: null, date: today, status: "present", check_in: "", check_out: "", notes: "" });
      setNote(t("تم تسجيل سجل الحضور."));
      list.reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const submitEdit = async (e: FormEvent) => {
    e.preventDefault();
    if (!editing) return;
    setBusy(true);
    setError(null);
    try {
      await api.patch(`/hr/attendance/${editing.id}`, {
        status: ef.status,
        check_in: ef.check_in || null,
        check_out: ef.check_out || null,
        notes: ef.notes.trim() || null,
      });
      setEditing(null);
      setNote(t("تم تحديث السجل؛ أعيد حساب التأخير والإضافي حسب الوردية."));
      list.reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const badge = (s: HrAttendance["status"]) => (
    <span className={`badge ${s === "present" ? "badge-confirmed" : s === "late" ? "badge-draft" : "badge-off"}`}>{ATT_STATUS[s]}</span>
  );

  return (
    <>
      <PageHeader title={t("الحضور والانصراف")}>
        <button className="btn btn-primary" onClick={() => { setError(null); setF({ employee: null, date: today, status: "present", check_in: "", check_out: "", notes: "" }); setOpenAdd(true); }}>
          {"+ "}{t("تسجيل حضور")}
        </button>
      </PageHeader>

      <AttendanceImportCard />

      <div className="toolbar" style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 14 }}>
        <div style={{ minWidth: 240 }}>
          <Lookup<HrEmployee>
            path="/hr/employees"
            value={emp}
            onChange={setEmp}
            label={(x) => `${x.full_name} (${x.code})`}
            placeholder={t("تصفية بموظف…")}
          />
        </div>
        <input type="date" value={dateF} onChange={(e) => setDateF(e.target.value)} title={t("تاريخ محدد")} />
        <select value={statusF} onChange={(e) => setStatusF(e.target.value)}>
          <option value="">{t("كل الحالات")}</option>
          {Object.entries(ATT_STATUS).map(([k, v]) => (<option key={k} value={k}>{v}</option>))}
        </select>
        {(emp || statusF || dateF) && (
          <button className="btn btn-sm" onClick={() => { setEmp(null); setStatusF(""); setDateF(""); }}>{t("مسح التصفية")}</button>
        )}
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
                <th>{t("التاريخ")}</th>
                <th>{t("الموظف")}</th>
                <th>{t("الدخول")}</th>
                <th>{t("الخروج")}</th>
                <th className="num">{t("تأخير (د)")}</th>
                <th className="num">{t("إضافي (د)")}</th>
                <th>{t("الحالة")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {(list.data ?? []).map((r) => (
                <tr key={r.id}>
                  <td>{r.work_date}</td>
                  <td><strong>{r.employee_name}</strong><span className="muted"> ({r.employee_code})</span></td>
                  <td dir="ltr">{r.check_in ?? "—"}</td>
                  <td dir="ltr">{r.check_out ?? "—"}</td>
                  <td className="num">{r.late_minutes || "—"}</td>
                  <td className="num">{r.overtime_minutes || "—"}</td>
                  <td>{badge(r.status)}</td>
                  <td className="actions">
                    <button className="btn-edit" onClick={() => { setEditing(r); setEf({ status: r.status, check_in: r.check_in ?? "", check_out: r.check_out ?? "", notes: r.notes ?? "" }); setError(null); }}>{t("تعديل")}</button>{" "}
                    <button
                      className="btn-delete"
                     
                      onClick={async () => { try { await api.del(`/hr/attendance/${r.id}`); list.reload(); } catch (err) { setError((err as Error).message); } }}
                    >
                      {t("حذف")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{t("لا توجد سجلات حضور مطابقة.")}</Empty>
        )}
      </div>
      <Pager list={list} />

      <AttendanceCorrectionsCard setError={setError} />

      {openAdd && (
        <Modal title={t("تسجيل حضور")} onClose={() => setOpenAdd(false)} wide>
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
              <Field label="التاريخ*">
                <input type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} required />
              </Field>
              <Field label="الحالة">
                <select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}>
                  {Object.entries(ATT_STATUS).map(([k, v]) => (<option key={k} value={k}>{v}</option>))}
                </select>
              </Field>
              <Field label="وقت الدخول" hint="يحسب التأخير حسب وردية الموظف تلقائيًا">
                <input dir="ltr" inputMode="numeric" pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$" value={f.check_in} onChange={(e) => setF({ ...f, check_in: e.target.value })} placeholder="09:00" />
              </Field>
              <Field label="وقت الخروج">
                <input dir="ltr" inputMode="numeric" pattern="^([01][0-9]|2[0-3]):[0-5][0-9]$" value={f.check_out} onChange={(e) => setF({ ...f, check_out: e.target.value })} placeholder="17:00" />
              </Field>
              <Field label="ملاحظات">
                <input value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} />
              </Field>
            </div>
            <div className="form-actions" style={{ marginTop: 14 }}>
              <button type="submit" className="btn btn-primary" disabled={busy || !f.employee} >{busy ? t("جارٍ الحفظ…") : t("حفظ السجل")}</button>
              <button type="button" className="btn" onClick={() => setOpenAdd(false)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}

      {editing && (
        <Modal title={`${t("تعديل حضور — ")}${editing.employee_name ?? ""} · ${editing.work_date}`} onClose={() => setEditing(null)} wide>
          <form onSubmit={submitEdit}>
            <Alert>{error}</Alert>
            <div className="form-grid">
              <Field label="الحالة">
                <select value={ef.status} onChange={(e) => setEf({ ...ef, status: e.target.value })}>
                  {Object.entries(ATT_STATUS).map(([k, v]) => (<option key={k} value={k}>{v}</option>))}
                </select>
              </Field>
              <Field label="وقت الدخول">
                <input dir="ltr" value={ef.check_in} onChange={(e) => setEf({ ...ef, check_in: e.target.value })} placeholder="09:00" />
              </Field>
              <Field label="وقت الخروج">
                <input dir="ltr" value={ef.check_out} onChange={(e) => setEf({ ...ef, check_out: e.target.value })} placeholder="17:00" />
              </Field>
              <Field label="ملاحظات">
                <input value={ef.notes} onChange={(e) => setEf({ ...ef, notes: e.target.value })} />
              </Field>
            </div>
            <div className="form-actions" style={{ marginTop: 14 }}>
              <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? t("جارٍ الحفظ…") : t("حفظ")}</button>
              <button type="button" className="btn" onClick={() => setEditing(null)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
