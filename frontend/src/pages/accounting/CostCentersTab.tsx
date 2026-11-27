/** المحاسبة — مراكز التكلفة (مقسّم من Accounting.tsx). */
import { useState, useRef, useEffect, FormEvent } from "react";
import { toast } from "../../toast";
import { api } from "../../api";
import { useFetch } from "../../hooks";
import type { CostCenter } from "../../types";
import { ActiveBadge, Alert, Empty, Field, Loading, Modal } from "../../ui";

// ============================================================ Cost Centers tab
export function CostCentersTab() {
  const cc = useFetch(() => api.get<CostCenter[]>("/cost-centers"), "cc");
  const { data: centers, loading: centersLoading, reload: reloadCenters } = cc;
  const seededRef = useRef(false);
  useEffect(() => {
    if (seededRef.current) return;
    if (centersLoading) return;
    if (centers && centers.length > 0) return;
    seededRef.current = true;
    void api.post("/chart-of-accounts/backfill-links", {}).then(() => reloadCenters()).catch(() => {});
  }, [centersLoading, centers, reloadCenters]);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({ code: "", name: "", is_active: true });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      await api.post("/cost-centers", { code: form.code.trim() || undefined, name: form.name.trim(), is_active: form.is_active });
      setOpen(false);
      cc.reload();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  const remove = async (c: CostCenter) => {
    if (!confirm(`حذف "${c.name}"؟`)) return;
    try { await api.del(`/cost-centers/${c.id}`); cc.reload(); } catch (e) { toast((e as Error).message, "error"); }
  };
  const list = cc.data ?? [];
  return (
    <>
      <div className="page-actions" style={{ marginBottom: 12 }}>
        <button className="btn btn-primary" onClick={() => { setForm({ code: "", name: "", is_active: true }); setOpen(true); setError(null); }}>+ إضافة مركز تكلفة</button>
      </div>
      <Alert>{cc.error}</Alert>
      {cc.loading && !list.length ? <Loading /> : list.length ? (
        <div className="table-wrap">
          <table>
            <thead><tr><th>الكود</th><th>الاسم</th><th>الحالة</th><th></th></tr></thead>
            <tbody>
              {list.map((c) => (
                <tr key={c.id}>
                  <td dir="ltr">{c.code}</td><td>{c.name}</td><td><ActiveBadge active={c.is_active} /></td>
                  <td><button className="btn-delete" onClick={() => remove(c)}>حذف</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Empty>لا توجد مراكز تكلفة</Empty>}
      {open && (
        <Modal title="إضافة مركز تكلفة" onClose={() => setOpen(false)}>
          <form onSubmit={submit}>
            <Alert>{error}</Alert>
            <div className="form-grid">
              <Field label="الكود" hint="اتركه فارغًا للتوليد التلقائي"><input dir="ltr" value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} /></Field>
              <Field label="الاسم"><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required /></Field>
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
