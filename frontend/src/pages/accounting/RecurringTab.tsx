/** المحاسبة — القيود المتكررة (مقسّم من Accounting.tsx). */
import { useState, FormEvent } from "react";
import { toast } from "../../toast";
import { api } from "../../api";
import { useFetch } from "../../hooks";
import type { ChartAccount, RecurringJournal } from "../../types";
import { ActiveBadge, Alert, Empty, Field, Loading, Modal } from "../../ui";

// ============================================================ Recurring Journals tab
export function RecurringTab() {
  const list = useFetch(() => api.get<RecurringJournal[]>("/recurring-journals"), "recurring");
  const accounts = useFetch(() => api.get<ChartAccount[]>("/chart-of-accounts"), "coa-recurring");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({ name: "", description: "", reference: "", day_of_month: "1", next_run_date: "" });
  const [items, setItems] = useState([
    { account_id: "", debit: "", credit: "" },
    { account_id: "", debit: "", credit: "" },
  ]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      await api.post("/recurring-journals", {
        name: form.name.trim(),
        description: form.description.trim(),
        reference: form.reference.trim() || null,
        day_of_month: Number(form.day_of_month) || 1,
        next_run_date: form.next_run_date,
        items: items.map((i) => ({
          account_id: Number(i.account_id),
          debit: i.debit || "0",
          credit: i.credit || "0",
        })),
      });
      setOpen(false);
      list.reload();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  const runAll = async () => {
    if (!confirm("ترحيل كل القيود المستحقة؟")) return;
    setBusy(true);
    try {
      const r: any = await api.post("/recurring-journals/run", {});
      toast(`تم ترحيل ${r?.count ?? 0} قيد`);
      list.reload();
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setBusy(false); }
  };
  const runOne = async (t: RecurringJournal) => {
    try {
      const r: any = await api.post(`/recurring-journals/run?template_id=${t.id}`, {});
      toast(`تم الترحيل (قيد #${r?.ran?.[0]?.entry_id ?? "—"})`);
      list.reload();
    } catch (e) { toast((e as Error).message, "error"); }
  };
  const remove = async (t: RecurringJournal) => {
    if (!confirm(`حذف قالب "${t.name}"؟`)) return;
    try { await api.del(`/recurring-journals/${t.id}`); list.reload(); } catch (e) { toast((e as Error).message, "error"); }
  };
  const rows = list.data ?? [];
  const leaves = (accounts.data ?? []).filter((a) => !a.is_group);
  return (
    <>
      <div className="page-actions" style={{ marginBottom: 12 }}>
        <button className="btn btn-primary" onClick={() => { setOpen(true); setError(null); }}>+ قالب متكرر</button>
        <button className="btn" onClick={runAll} disabled={busy}>▶️ ترحيل المستحق الآن</button>
      </div>
      <Alert>{list.error}</Alert>
      {list.loading && !rows.length ? <Loading /> : rows.length ? (
        <div className="table-wrap">
          <table>
            <thead><tr><th>الاسم</th><th>الوصف</th><th>الاستحقاق القادم</th><th>الحالة</th><th></th></tr></thead>
            <tbody>
              {rows.map((t) => (
                <tr key={t.id}>
                  <td>{t.name}</td>
                  <td>{t.description}{t.reference ? ` · ${t.reference}` : ""}</td>
                  <td dir="ltr">{t.next_run_date}</td>
                  <td><ActiveBadge active={t.is_active} /></td>
                  <td>
                    {t.is_active && new Date(t.next_run_date) <= new Date() && (
                      <button className="btn btn-sm btn-primary" onClick={() => runOne(t)}>ترحيل</button>
                    )}{" "}
                    <button className="btn-delete" onClick={() => remove(t)}>حذف</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Empty>لا توجد قوالب متكررة — أضف إيجارًا أو قسطًا يتكرر شهريًا</Empty>}
      {open && (
        <Modal title="قالب قيد متكرر" onClose={() => setOpen(false)} wide>
          <form onSubmit={submit}>
            <Alert>{error}</Alert>
            <div className="form-grid">
              <Field label="الاسم"><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required /></Field>
              <Field label="الوصف على القيد"><input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} required /></Field>
              <Field label="المرجع"><input value={form.reference} onChange={(e) => setForm({ ...form, reference: e.target.value })} /></Field>
              <Field label="يوم الاستحقاق (1-28)"><input type="number" min="1" max="28" value={form.day_of_month} onChange={(e) => setForm({ ...form, day_of_month: e.target.value })} /></Field>
              <Field label="أول استحقاق"><input type="date" value={form.next_run_date} onChange={(e) => setForm({ ...form, next_run_date: e.target.value })} required /></Field>
            </div>
            <h4 style={{ margin: "12px 0 6px" }}>البنود (لازم تتوازن)</h4>
            <div className="table-wrap">
              <table>
                <thead><tr><th>الحساب</th><th>مدين</th><th>دائن</th><th></th></tr></thead>
                <tbody>
                  {items.map((it, i) => (
                    <tr key={i}>
                      <td>
                        <select value={it.account_id} onChange={(e) => setItems(items.map((x, ix) => (ix === i ? { ...x, account_id: e.target.value } : x)))} required>
                          <option value="">—</option>
                          {leaves.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                        </select>
                      </td>
                      <td><input type="number" step="0.01" value={it.debit} onChange={(e) => setItems(items.map((x, ix) => (ix === i ? { ...x, debit: e.target.value } : x)))} /></td>
                      <td><input type="number" step="0.01" value={it.credit} onChange={(e) => setItems(items.map((x, ix) => (ix === i ? { ...x, credit: e.target.value } : x)))} /></td>
                      <td><button type="button" className="btn btn-sm btn-danger" onClick={() => setItems(items.filter((_, ix) => ix !== i))}>×</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <button type="button" className="btn btn-sm" onClick={() => setItems([...items, { account_id: "", debit: "", credit: "" }])}>+ بند</button>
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
