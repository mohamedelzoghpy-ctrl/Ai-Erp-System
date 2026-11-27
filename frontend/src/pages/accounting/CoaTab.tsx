/** المحاسبة — شجرة الحسابات + استيراد Excel (مقسّم من Accounting.tsx). */
import { useState, useRef, useEffect, FormEvent } from "react";
import { toast } from "../../toast";
import { api } from "../../api";
import { money, num } from "../../format";
import { useFetch } from "../../hooks";
import { ImportProgress, useImportProgress } from "../../importProgress";
import type { ChartAccount } from "../../types";
import { ActiveBadge, Alert, Empty, Field, Loading, Modal } from "../../ui";

// ============================================================ CoA tab
/** رد استيراد شجرة الحسابات (معاينة أو تطبيق) — التكرار داخل الملف والموجود مسبقًا يُبلَّغ عنهما. */
interface CoaImportReply {
  preview: boolean;
  rows: number;
  will_create?: number;
  created: number;
  duplicates: number;
  skipped_existing: number;
  errors: string[];
  sample?: { row: number; code: string; name: string; type: string; result: string }[];
}

export function CoaTab() {
  const accounts = useFetch(() => api.get<ChartAccount[]>("/chart-of-accounts"), "coa");
  const { data: accountData, loading: accountsLoading, reload: reloadAccounts } = accounts;
  const seededRef = useRef(false);
  useEffect(() => {
    if (seededRef.current) return;
    if (accountsLoading) return;
    if (accountData && accountData.length > 0) {
      seededRef.current = true;
      void api.post("/chart-of-accounts/backfill-links", {}).catch(() => {});
      return;
    }
    seededRef.current = true;
    void api.post("/chart-of-accounts/seed", {}).then(() => {
      api.post("/chart-of-accounts/backfill-links", {}).catch(() => {});
      reloadAccounts();
    }).catch(() => {});
  }, [accountsLoading, accountData, reloadAccounts]);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<ChartAccount | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [form, setForm] = useState({ code: "", name: "", type: "asset", parent_id: "", is_group: false, is_active: true });

  const openCreate = () => {
    setEditing(null);
    setForm({ code: "", name: "", type: "asset", parent_id: "", is_group: false, is_active: true });
    setOpen(true);
    setError(null);
  };
  const openEdit = (a: ChartAccount) => {
    setEditing(a);
    setForm({ code: a.code, name: a.name, type: a.type, parent_id: a.parent_id ? String(a.parent_id) : "", is_group: a.is_group, is_active: a.is_active });
    setOpen(true);
    setError(null);
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const payload: any = {
        code: form.code.trim() || undefined,
        name: form.name.trim(),
        type: form.type,
        is_group: form.is_group,
        is_active: form.is_active,
        parent_id: form.parent_id ? Number(form.parent_id) : null,
      };
      if (editing) await api.put(`/chart-of-accounts/${editing.id}`, payload);
      else await api.post("/chart-of-accounts", payload);
      setOpen(false);
      accounts.reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const remove = async (a: ChartAccount) => {
    if (!confirm(`حذف الحساب "${a.name}"؟`)) return;
    try {
      await api.del(`/chart-of-accounts/${a.id}`);
      accounts.reload();
    } catch (e) {
      toast((e as Error).message, "error");
    }
  };

  // استيراد الشجرة: فحص الملف أولًا (معاينة بلا تسجيل) — المكرر/الموجود مسبقًا يُكشف قبل أي كتابة
  const importRef = useRef<HTMLInputElement | null>(null);
  const prog = useImportProgress();
  const [importChecking, setImportChecking] = useState(false);
  const [importApplying, setImportApplying] = useState(false);
  const [pendingImport, setPendingImport] = useState<{ file: File; reply: CoaImportReply } | null>(null);

  const checkImportFile = async (file: File) => {
    setImportChecking(true);
    try {
      const res = await prog.runJob<CoaImportReply>({
        path: "/chart-of-accounts/import/jobs",
        fields: { preview: true },
        file,
        poll: (id) => `/chart-of-accounts/import/jobs/${id}`,
      });
      prog.reset();
      if (res) setPendingImport({ file, reply: res });
    } catch (e) { prog.reset(); toast((e as Error).message, "error"); }
    finally { setImportChecking(false); }
  };

  const confirmImport = async () => {
    if (!pendingImport) return;
    setImportApplying(true);
    try {
      const res = await prog.runJob<CoaImportReply>({
        path: "/chart-of-accounts/import/jobs",
        fields: { preview: false },
        file: pendingImport.file,
        poll: (id) => `/chart-of-accounts/import/jobs/${id}`,
        rowsHint: pendingImport.reply.rows,
      });
      prog.reset();
      if (!res) return;
      toast(
        `اكتمل استيراد الشجرة: ${num(res.created)} حساب` +
        (res.duplicates ? ` · تخطي ${num(res.duplicates)} مكرر داخل الملف` : "") +
        (res.skipped_existing ? ` · ${num(res.skipped_existing)} موجود مسبقًا` : "") +
        (res.errors.length ? ` · ${num(res.errors.length)} خطأ` : ""),
      );
      setPendingImport(null);
      accounts.reload();
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setImportApplying(false); }
  };

  const list = accounts.data ?? [];
  const byId = new Map(list.map((a) => [a.id, a]));

  return (
    <>
      <div className="page-actions" style={{ marginBottom: 12, gap: 8 }}>
        <button className="btn btn-primary" onClick={openCreate}>+ إضافة حساب</button>
        <input ref={importRef} type="file" accept=".csv,.xlsx,text/csv" style={{ display: "none" }}
          onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void checkImportFile(f); }} />
        <button className="btn" disabled={importChecking} title="استيراد شجرة حسابات CSV/Excel (code, name, type) — فحص ومراجعة قبل الرفع"
          onClick={() => importRef.current?.click()}>
          {importChecking ? "… جارٍ الفحص" : "⬆️ استيراد شجرة (CSV/Excel)"}
        </button>
        <div style={{ display: "inline-flex", gap: 6, padding: 4, background: "var(--bg, #f1f5f9)", borderRadius: 8, border: "1px solid var(--border)" }}>
          <button
            className="btn btn-sm"
            title="توليد شجرة حسابات افتراضية (71 حساب) — idempotent"
            style={{ background: "transparent", border: "none" }}
            onClick={() => api.post("/chart-of-accounts/seed", {}).then((r: any) => { toast(`تم توليد ${r?.created ?? 0} حساب`); accounts.reload(); }).catch((e) => toast((e as Error).message, "error"))}
          >
            🌱 توليد افتراضية
          </button>
          <span style={{ width: 1, background: "var(--border)", margin: "2px 0" }} />
          <button
            className="btn btn-sm"
            title="ربط الكيانات القديمة (safes/banks/suppliers/customers) بالحسابات"
            style={{ background: "transparent", border: "none" }}
            onClick={() => api.post("/chart-of-accounts/backfill-links", {}).then((r: any) => { toast(`تم ربط ${r?.linked ?? 0} كيان`); accounts.reload(); }).catch((e) => toast((e as Error).message, "error"))}
          >
            🔗 ربط الكيانات
          </button>
        </div>
      </div>
      <Alert>{accounts.error}</Alert>
      <ImportProgress state={prog.state} onCancel={prog.cancel} />
      {pendingImport && (
        <Modal title="مراجعة شجرة الحسابات قبل الرفع" onClose={() => setPendingImport(null)}>
          <p style={{ marginTop: 0, color: "var(--muted, #6B778A)", fontSize: 13 }}>
            الملف: <b dir="ltr">{pendingImport.file.name}</b> — فحص بدون تسجيل، الرفع الفعلي يتم بعد تأكيدك.
          </p>
          <div style={{ display: "flex", gap: 10, margin: "14px 0" }}>
            <div style={{ flex: 1, padding: 12, borderRadius: 10, background: "#e8f5e9", color: "#1b5e20", textAlign: "center" }}>
              <div style={{ fontSize: 26, fontWeight: 700 }}>{num(pendingImport.reply.will_create ?? pendingImport.reply.created)}</div>
              <div style={{ fontSize: 12 }}>حساب سليم سيُضاف</div>
            </div>
            <div style={{ flex: 1, padding: 12, borderRadius: 10, background: pendingImport.reply.duplicates > 0 ? "#fff8f1" : "#efeef4", color: pendingImport.reply.duplicates > 0 ? "#8a5a00" : "#555", textAlign: "center" }}>
              <div style={{ fontSize: 26, fontWeight: 700 }}>{num(pendingImport.reply.duplicates)}</div>
              <div style={{ fontSize: 12 }}>مكرر داخل الملف</div>
            </div>
            <div style={{ flex: 1, padding: 12, borderRadius: 10, background: pendingImport.reply.skipped_existing > 0 ? "#fff8f1" : "#efeef4", color: pendingImport.reply.skipped_existing > 0 ? "#8a5a00" : "#555", textAlign: "center" }}>
              <div style={{ fontSize: 26, fontWeight: 700 }}>{num(pendingImport.reply.skipped_existing)}</div>
              <div style={{ fontSize: 12 }}>موجود مسبقًا في الشجرة</div>
            </div>
            <div style={{ flex: 1, padding: 12, borderRadius: 10, background: pendingImport.reply.errors.length ? "#fdecea" : "#efeef4", color: pendingImport.reply.errors.length ? "#93321b" : "#555", textAlign: "center" }}>
              <div style={{ fontSize: 26, fontWeight: 700 }}>{num(pendingImport.reply.errors.length)}</div>
              <div style={{ fontSize: 12 }}>خطأ</div>
            </div>
          </div>
          {pendingImport.reply.sample?.length ? (
            <div className="table-wrap" style={{ maxHeight: 180, overflowY: "auto", border: "1px solid var(--border, #e2e8f0)", borderRadius: 8, marginBottom: 12 }}>
              <table style={{ fontSize: 12.5 }}>
                <thead><tr><th>السطر</th><th>الكود</th><th>الاسم</th><th>النوع</th><th>النتيجة</th></tr></thead>
                <tbody>
                  {pendingImport.reply.sample.map((r, i) => (
                    <tr key={i}>
                      <td dir="ltr">{r.row}</td>
                      <td dir="ltr">{r.code}</td>
                      <td>{r.name}</td>
                      <td>{r.type}</td>
                      <td>{r.result}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
          {pendingImport.reply.errors.length > 0 && (
            <ul dir="rtl" style={{ maxHeight: 140, overflowY: "auto", margin: "0 0 14px", paddingRight: 18, fontSize: 13, color: "#93321b" }}>
              {pendingImport.reply.errors.slice(0, 10).map((err, i) => <li key={i}>{err}</li>)}
              {pendingImport.reply.errors.length > 10 && <li>… ({num(pendingImport.reply.errors.length - 10)} أخرى)</li>}
            </ul>
          )}
          <div style={{ display: "flex", gap: 8 }}>
            <button className="btn btn-primary" disabled={importApplying || !(pendingImport.reply.will_create ?? pendingImport.reply.created)} onClick={() => void confirmImport()} style={{ flex: 1 }}>
              {importApplying ? "… جارٍ الرفع" : `تأكيد الرفع (${num(pendingImport.reply.will_create ?? pendingImport.reply.created)} حساب)`}
            </button>
            <button className="btn" disabled={importApplying} onClick={() => setPendingImport(null)}>إلغاء</button>
          </div>
        </Modal>
      )}
      {accounts.loading && !list.length ? <Loading /> : list.length ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>الكود</th><th>الاسم</th><th>النوع</th><th>الأب</th><th>المجموعة</th><th>الرصيد</th><th>الحالة</th><th></th>
              </tr>
            </thead>
            <tbody>
              {list.map((a) => (
                <tr key={a.id}>
                  <td dir="ltr">{a.code}</td>
                  <td>{a.name}</td>
                  <td>{a.type}</td>
                  <td>{a.parent_id ? byId.get(a.parent_id)?.name ?? a.parent_id : "—"}</td>
                  <td>{a.is_group ? "نعم" : "لا"}</td>
                  <td className="num">{money(a.balance)}</td>
                  <td><ActiveBadge active={a.is_active} /></td>
                  <td>
                    <button className="btn-edit" onClick={() => openEdit(a)}>تعديل</button>{" "}
                    <button className="btn-delete" onClick={() => remove(a)}>حذف</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Empty>لا توجد حسابات</Empty>}

      {open && (
        <Modal title={editing ? "تعديل حساب" : "إضافة حساب"} onClose={() => setOpen(false)}>
          <form onSubmit={submit}>
            <Alert>{error}</Alert>
            <div className="form-grid">
              <Field label="الكود" hint="اتركه فارغًا → توليد تلقائي حسب النوع">
                <input dir="ltr" value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} />
              </Field>
              <Field label="الاسم">
                <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required />
              </Field>
            </div>
            <div className="form-grid">
              <Field label="النوع">
                <select value={form.type} onChange={(e) => setForm({ ...form, type: e.target.value })}>
                  <option value="asset">asset</option>
                  <option value="liability">liability</option>
                  <option value="equity">equity</option>
                  <option value="revenue">revenue</option>
                  <option value="expense">expense</option>
                </select>
              </Field>
              <Field label="الحساب الأب">
                <select value={form.parent_id} onChange={(e) => setForm({ ...form, parent_id: e.target.value })}>
                  <option value="">— بدون —</option>
                  {list.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                </select>
              </Field>
            </div>
            <div className="form-grid">
              <Field label="مجموعة (group)">
                <input type="checkbox" checked={form.is_group} onChange={(e) => setForm({ ...form, is_group: e.target.checked })} />
              </Field>
              <Field label="active">
                <input type="checkbox" checked={form.is_active} onChange={(e) => setForm({ ...form, is_active: e.target.checked })} />
              </Field>
            </div>
            <div className="form-actions">
              <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "..." : "حفظ"}</button>
              <button type="button" className="btn" onClick={() => setOpen(false)}>إلغاء</button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
