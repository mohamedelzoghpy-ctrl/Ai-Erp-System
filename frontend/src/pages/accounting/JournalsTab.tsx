/** المحاسبة — القيود اليدوية وحوار روابط المرجع (مقسّم من Accounting.tsx). */
import { useState, FormEvent } from "react";
import { toast } from "../../toast";
import { api } from "../../api";
import { useAuth } from "../../auth";
import { money } from "../../format";
import { useFetch } from "../../hooks";
import type { ChartAccount, CostCenter, JournalEntry } from "../../types";
import { Alert, Empty, Field, Loading, Modal } from "../../ui";

// ============================================================ Journal Entries tab
/** حوار «ما خلف المرجع»: القيود المحاسبية + حركات المخزون لمستند واحد (SO-7 / PO-12…). */
function RefLinksDialog({ docRef, onClose }: { docRef: string; onClose: () => void }) {
  const { can } = useAuth();
  const [activeRef, setActiveRef] = useState(docRef);
  const [input, setInput] = useState(docRef);
  const wantJes = can("accounting.journal.view");
  const wantMovs = can("inventory.product.movements");
  const jes = useFetch<{ ref: string; items: { id: number; date: string | null; description: string; reference: string | null; status: string; total: number; items: number }[] } | null>(
    () => (wantJes ? api.get(`/documents/by-ref/journal?ref=${encodeURIComponent(activeRef)}`) : Promise.resolve(null)),
    `doc-jes-${activeRef}-${wantJes}`,
  );
  const movs = useFetch<{ ref: string; items: { id: number; created_at: string | null; sku: string; product: string; warehouse: string; change: number; reason: string; reference: string | null }[] } | null>(
    () => (wantMovs ? api.get(`/documents/by-ref/movements?ref=${encodeURIComponent(activeRef)}`) : Promise.resolve(null)),
    `doc-movs-${activeRef}-${wantMovs}`,
  );

  return (
    <Modal title={`🔗 روابط المستند: ${activeRef}`} onClose={onClose} wide>
      <div style={{ display: "flex", gap: 8, marginBottom: 12, alignItems: "center" }}>
        <input
          style={{ padding: "6px 10px", borderRadius: 8, border: "1px solid var(--border, #e2e8f0)", width: 220 }}
          value={input}
          placeholder="SO-7 أو PO-12…"
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") { setActiveRef(input.trim()); } }}
        />
        <button className="btn btn-sm" onClick={() => setActiveRef(input.trim())}>ابحث</button>
      </div>
      <Alert>{jes?.error || movs?.error}</Alert>

      {wantJes && jes && (
        <>
          <b style={{ fontSize: 13 }}>📗 القيود المحاسبية</b>
          {jes.loading ? <Loading /> : jes.data && jes.data.items.length ? (
            <div className="table-wrap" style={{ margin: "6px 0 14px" }}>
              <table>
                <thead><tr><th>#</th><th>التاريخ</th><th>البيان</th><th>المرجع</th><th>الإجمالي</th><th>الحالة</th></tr></thead>
                <tbody>
                  {jes.data.items.map((j) => (
                    <tr key={j.id}>
                      <td>JE-{j.id}</td>
                      <td>{j.date ?? "—"}</td>
                      <td>{j.description}</td>
                      <td>{j.reference ?? "—"}</td>
                      <td>{money(j.total)}</td>
                      <td>{j.status === "posted" ? "مُرحّل" : "بانتظار الاعتماد"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <Empty>لا قيود بهذا المرجع — الدفتر مستقر.</Empty>}
        </>
      )}

      {wantMovs && movs && (
        <>
          <b style={{ fontSize: 13 }}>📦 حركات المخزون</b>
          {movs.loading ? <Loading /> : movs.data && movs.data.items.length ? (
            <div className="table-wrap" style={{ margin: "6px 0" }}>
              <table>
                <thead><tr><th>الصنف</th><th>المخزن</th><th>التغيير</th><th>السبب</th><th>المرجع</th><th>التاريخ</th></tr></thead>
                <tbody>
                  {movs.data.items.map((m) => (
                    <tr key={m.id}>
                      <td><span className="muted">{m.sku}</span> {m.product}</td>
                      <td>{m.warehouse}</td>
                      <td style={{ color: m.change >= 0 ? "var(--ok, #15803d)" : "var(--danger, #b91c1c)", fontWeight: 700 }}>
                        {m.change >= 0 ? "+" : ""}{numFmt(m.change)}
                      </td>
                      <td>{m.reason}</td>
                      <td>{m.reference ?? "—"}</td>
                      <td className="muted" style={{ fontSize: 12 }}>{(m.created_at ?? "").slice(0, 16).replace("T", " ")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <Empty>لا حركات مخزون بهذا المرجع (مستند بلا أثر مخزني).</Empty>}
        </>
      )}
    </Modal>
  );
}

function numFmt(v: number) {
  return new Intl.NumberFormat("ar-EG", { maximumFractionDigits: 2 }).format(v);
}

export function JournalsTab() {
  const { can } = useAuth();
  const je = useFetch(() => api.get<JournalEntry[]>("/journal-entries"), "je");
  const coa = useFetch(() => api.get<ChartAccount[]>("/chart-of-accounts"), "coa2");
  const cc = useFetch(() => api.get<CostCenter[]>("/cost-centers"), "cc2");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({ date: "", description: "", reference: "" });
  const [refLinks, setRefLinks] = useState<string | null>(null);
  const [items, setItems] = useState<{ account_id: string; debit: string; credit: string; cost_center_id: string; notes: string }[]>([
    { account_id: "", debit: "", credit: "", cost_center_id: "", notes: "" },
    { account_id: "", debit: "", credit: "", cost_center_id: "", notes: "" },
  ]);

  const addItem = () => setItems([...items, { account_id: "", debit: "", credit: "", cost_center_id: "", notes: "" }]);
  const removeItem = (i: number) => setItems(items.filter((_, idx) => idx !== i));
  const updateItem = (i: number, patch: Partial<typeof items[0]>) => setItems(items.map((it, idx) => (idx === i ? { ...it, ...patch } : it)));

  const totalD = items.reduce((s, i) => s + (Number(i.debit) || 0), 0);
  const totalC = items.reduce((s, i) => s + (Number(i.credit) || 0), 0);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      await api.post("/journal-entries", {
        date: form.date || undefined,
        description: form.description.trim(),
        reference: form.reference.trim() || null,
        items: items.map((i) => ({
          account_id: Number(i.account_id),
          debit: i.debit || "0",
          credit: i.credit || "0",
          cost_center_id: i.cost_center_id ? Number(i.cost_center_id) : null,
          notes: i.notes.trim() || null,
        })),
      });
      setOpen(false);
      je.reload();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  const remove = async (j: JournalEntry) => {
    if (!confirm("حذف القيد؟")) return;
    try { await api.del(`/journal-entries/${j.id}`); je.reload(); } catch (e) { toast((e as Error).message, "error"); }
  };
  const decide = async (j: JournalEntry, approve: boolean) => {
    if (!confirm(approve ? "اعتماد القيد وترحيل أرصدته؟" : "رفض القيد وحذفه؟")) return;
    try { await api.post(`/journal-entries/${j.id}/${approve ? "approve" : "reject"}`, {}); je.reload(); } catch (e) { toast((e as Error).message, "error"); }
  };
  const list = je.data ?? [];
  const accounts = coa.data ?? [];
  const centers = cc.data ?? [];
  const [refSearch, setRefSearch] = useState("");
  return (
    <>
      {/* بحث تشعبي بالمرجع: القيود + حركات المخزون لمستند واحد بضغطة */}
      {(can("accounting.journal.view") || can("inventory.product.movements")) && (
        <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 10, flexWrap: "wrap" }}>
          <input
            style={{ padding: "6px 10px", borderRadius: 8, border: "1px solid var(--border, #e2e8f0)", width: 200 }}
            placeholder="بحث بالمرجع: SO-7 · PO-12…"
            value={refSearch}
            onChange={(e) => setRefSearch(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && refSearch.trim()) setRefLinks(refSearch.trim()); }}
          />
          <button className="btn btn-sm" disabled={!refSearch.trim()} onClick={() => setRefLinks(refSearch.trim())}>
            🔗 ما خلف هذا المرجع
          </button>
        </div>
      )}
      <div className="page-actions" style={{ marginBottom: 12 }}>
        {can("accounting.journal.create") && <button className="btn btn-primary" onClick={() => {
          setForm({ date: "", description: "", reference: "" });
          setItems([{ account_id: "", debit: "", credit: "", cost_center_id: "", notes: "" }, { account_id: "", debit: "", credit: "", cost_center_id: "", notes: "" }]);
          setError(null);
          setOpen(true);
        }}>+ إضافة قيد</button>}
      </div>
      <Alert>{je.error}</Alert>
      {je.loading && !list.length ? <Loading /> : list.length ? (
        <div className="table-wrap">
          <table>
            <thead><tr><th>#</th><th>التاريخ</th><th>الوصف</th><th>المرجع</th><th>البنود</th><th></th></tr></thead>
            <tbody>
              {list.map((j) => (
                <tr key={j.id} style={j.status === "pending_approval" ? { background: "rgba(245,158,11,.08)" } : undefined}>
                  <td>{j.id}</td><td>{j.date}</td><td>{j.description}{j.status === "pending_approval" ? " ⏳ بانتظار الاعتماد" : ""}</td><td>{j.reference ?? "—"}</td>
                  <td>{j.items.length}</td>
                  <td>
                    {j.status === "pending_approval" && can("accounting.journal.approve") && can("accounting.journal.post") && <button className="btn btn-sm btn-primary" onClick={() => decide(j, true)}>اعتماد ✔</button>}{" "}
                    {j.status === "pending_approval" && can("accounting.journal.reject") && <button className="btn btn-sm" onClick={() => decide(j, false)}>رفض ✖</button>}{" "}
                    {j.status !== "pending_approval" && can("accounting.journal.delete") && <button className="btn-delete" onClick={() => remove(j)}>حذف</button>}{" "}
                    {j.reference && (can("inventory.product.movements") || can("accounting.journal.view")) && (
                      <button className="btn btn-sm" title="القيد والحركات المرتبطة" onClick={() => setRefLinks(j.reference!)}>
                        🔗 ما خلف المرجع
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Empty>لا توجد قيود</Empty>}
      {open && (
        <Modal title="إضافة قيد" onClose={() => setOpen(false)} wide>
          <form onSubmit={submit}>
            <Alert>{error}</Alert>
            <div className="form-grid">
              <Field label="التاريخ"><input type="date" value={form.date} onChange={(e) => setForm({ ...form, date: e.target.value })} /></Field>
              <Field label="الوصف"><input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} required /></Field>
              <Field label="المرجع"><input value={form.reference} onChange={(e) => setForm({ ...form, reference: e.target.value })} /></Field>
            </div>
            <h4 style={{ margin: "12px 0 6px" }}>البنود</h4>
            <div className="table-wrap">
              <table>
                <thead><tr><th>الحساب</th><th>مدين</th><th>دائن</th><th>مركز التكلفة</th><th>ملاحظات</th><th></th></tr></thead>
                <tbody>
                  {items.map((it, i) => (
                    <tr key={i}>
                      <td>
                        <select value={it.account_id} onChange={(e) => updateItem(i, { account_id: e.target.value })} required>
                          <option value="">—</option>
                          {accounts.filter((a) => !a.is_group).map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                        </select>
                      </td>
                      <td><input type="number" step="0.01" value={it.debit} onChange={(e) => updateItem(i, { debit: e.target.value })} /></td>
                      <td><input type="number" step="0.01" value={it.credit} onChange={(e) => updateItem(i, { credit: e.target.value })} /></td>
                      <td>
                        <select value={it.cost_center_id} onChange={(e) => updateItem(i, { cost_center_id: e.target.value })}>
                          <option value="">—</option>
                          {centers.map((c) => <option key={c.id} value={c.id}>{c.code} — {c.name}</option>)}
                        </select>
                      </td>
                      <td><input value={it.notes} onChange={(e) => updateItem(i, { notes: e.target.value })} /></td>
                      <td><button type="button" className="btn btn-sm btn-danger" onClick={() => removeItem(i)}>×</button></td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr>
                    <td><strong>الإجمالي</strong></td>
                    <td className="num"><strong>{totalD.toFixed(2)}</strong></td>
                    <td className="num"><strong>{totalC.toFixed(2)}</strong></td>
                    <td colSpan={3} className={totalD === totalC ? "" : "low"}>{totalD === totalC ? "متوازن ✓" : "غير متوازن"}</td>
                  </tr>
                </tfoot>
              </table>
            </div>
            <div className="page-actions" style={{ marginTop: 8 }}>
              <button type="button" className="btn btn-sm" onClick={addItem}>+ بند</button>
            </div>
            <div className="form-actions">
              <button type="submit" className="btn btn-primary" disabled={busy || totalD !== totalC}>{busy ? "..." : "حفظ"}</button>
              <button type="button" className="btn" onClick={() => setOpen(false)}>إلغاء</button>
            </div>
          </form>
        </Modal>
      )}
      {refLinks && <RefLinksDialog docRef={refLinks} onClose={() => setRefLinks(null)} />}
    </>
  );
}
