/** المحاسبة — السنوات المالية (مقسّم من Accounting.tsx). */
import { useState, useRef, useEffect, FormEvent } from "react";
import { toast } from "../../toast";
import { api } from "../../api";
import { useFetch } from "../../hooks";
import type { FiscalYear } from "../../types";
import { Alert, Empty, Field, Loading, Modal } from "../../ui";

// ============================================================ Fiscal Years tab
export function FiscalYearsTab() {
  const fy = useFetch(() => api.get<FiscalYear[]>("/fiscal-years"), "fy");
  const { data: fiscalYears, loading: yearsLoading, reload: reloadYears } = fy;
  const seededRef = useRef(false);
  useEffect(() => {
    if (seededRef.current) return;
    if (yearsLoading) return;
    if (fiscalYears && fiscalYears.length > 0) return;
    seededRef.current = true;
    void api.post("/chart-of-accounts/backfill-links", {}).then(() => reloadYears()).catch(() => {});
  }, [yearsLoading, fiscalYears, reloadYears]);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({ name: "", start_date: "", end_date: "", is_closed: false });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      await api.post("/fiscal-years", { name: form.name.trim(), start_date: form.start_date, end_date: form.end_date, is_closed: form.is_closed });
      setOpen(false);
      fy.reload();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  const remove = async (f: FiscalYear) => {
    if (!confirm(`حذف "${f.name}"؟`)) return;
    try { await api.del(`/fiscal-years/${f.id}`); fy.reload(); } catch (e) { toast((e as Error).message, "error"); }
  };
  const toggleClosed = async (f: FiscalYear) => {
    try { await api.patch(`/fiscal-years/${f.id}`, { is_closed: !f.is_closed }); fy.reload(); } catch (e) { toast((e as Error).message, "error"); }
  };
  const list = fy.data ?? [];
  return (
    <>
      <div className="page-actions" style={{ marginBottom: 12 }}>
        <button className="btn btn-primary" onClick={() => { setForm({ name: "", start_date: "", end_date: "", is_closed: false }); setOpen(true); setError(null); }}>+ إضافة سنة مالية</button>
      </div>
      <Alert>{fy.error}</Alert>
      {fy.loading && !list.length ? <Loading /> : list.length ? (
        <div className="table-wrap">
          <table>
            <thead><tr><th>الاسم</th><th>البداية</th><th>النهاية</th><th>مغلقة</th><th></th></tr></thead>
            <tbody>
              {list.map((f) => (
                <tr key={f.id}>
                  <td>{f.name}</td><td>{f.start_date}</td><td>{f.end_date}</td>
                  <td>{f.is_closed ? "نعم" : "لا"}</td>
                  <td>
                    <button className="btn btn-sm" onClick={() => toggleClosed(f)}>{f.is_closed ? "فتح" : "إغلاق"}</button>{" "}
                    <button className="btn-delete" onClick={() => remove(f)}>حذف</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Empty>لا توجد سنوات مالية</Empty>}
      {open && (
        <Modal title="إضافة سنة مالية" onClose={() => setOpen(false)}>
          <form onSubmit={submit}>
            <Alert>{error}</Alert>
            <div className="form-grid">
              <Field label="الاسم"><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required /></Field>
              <Field label="البداية"><input type="date" value={form.start_date} onChange={(e) => setForm({ ...form, start_date: e.target.value })} required /></Field>
              <Field label="النهاية"><input type="date" value={form.end_date} onChange={(e) => setForm({ ...form, end_date: e.target.value })} required /></Field>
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
