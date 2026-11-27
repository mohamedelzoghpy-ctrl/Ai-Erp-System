/** المحاسبة — الأصول الثابتة وإهلاكها (مقسّم من Accounting.tsx). */
import { useState, FormEvent } from "react";
import { toast } from "../../toast";
import { api } from "../../api";
import { money } from "../../format";
import { useFetch } from "../../hooks";
import type { FixedAsset } from "../../types";
import { Alert, Empty, Field, Loading, Modal } from "../../ui";

// ============================================================ Fixed Assets tab
export function FixedAssetsTab() {
  const fa = useFetch(() => api.get<FixedAsset[]>("/fixed-assets"), "fa");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({ code: "", name: "", asset_type: "", purchase_date: "", cost: "", current_book_value: "", depreciation_method: "", useful_life_years: "", salvage_value: "0" });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      await api.post("/fixed-assets", {
        code: form.code.trim() || undefined,
        name: form.name.trim(),
        asset_type: form.asset_type.trim(),
        purchase_date: form.purchase_date,
        cost: form.cost,
        current_book_value: form.current_book_value || form.cost,
        depreciation_method: form.depreciation_method.trim(),
        useful_life_years: Number(form.useful_life_years),
        salvage_value: form.salvage_value || "0",
      });
      setOpen(false);
      fa.reload();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  const remove = async (a: FixedAsset) => {
    if (!confirm(`حذف "${a.name}"؟`)) return;
    try { await api.del(`/fixed-assets/${a.id}`); fa.reload(); } catch (e) { toast((e as Error).message, "error"); }
  };
  const depreciate = async (a: FixedAsset) => {
    const input = prompt(`مبلغ الإهلاك لـ "${a.name}" (القيمة الدفترية: ${money(a.current_book_value)}):`, "0.00");
    if (input === null) return;
    const amount = Number(input);
    if (!amount || amount <= 0) { toast("أدخل مبلغًا موجبًا"); return; }
    try { await api.post(`/fixed-assets/${a.id}/depreciate`, { amount: String(amount) }); fa.reload(); } catch (e) { toast((e as Error).message, "error"); }
  };
  const dispose = async (a: FixedAsset) => {
    const input = prompt(`عائدات بيع "${a.name}" (القيمة الدفترية: ${money(a.current_book_value)}). اكتب 0 للاستبعاد بالكتابة:`, "0.00");
    if (input === null) return;
    const proceeds = Number(input);
    if (Number.isNaN(proceeds) || proceeds < 0) { toast("أدخل مبلغًا صحيحًا"); return; }
    if (!confirm(`تأكيد استبعاد "${a.name}"؟ سيُرحّل قيد الاستبعاد ولا يمكن التراجع.`)) return;
    try { await api.post(`/fixed-assets/${a.id}/dispose`, { disposal_proceeds: String(proceeds) }); fa.reload(); } catch (e) { toast((e as Error).message, "error"); }
  };
  const list = fa.data ?? [];
  return (
    <>
      <div className="page-actions" style={{ marginBottom: 12 }}>
        <button className="btn btn-primary" onClick={() => { setForm({ code: "", name: "", asset_type: "", purchase_date: "", cost: "", current_book_value: "", depreciation_method: "", useful_life_years: "", salvage_value: "0" }); setOpen(true); setError(null); }}>+ إضافة أصل</button>
        <button className="btn" onClick={async () => {
          if (!confirm("ترحيل الإهلاك الشهري المجمع لكل الأصول النشطة (قسط ثابت)؟")) return;
          try {
            const r: any = await api.post("/fixed-assets/depreciate-all", {});
            toast(r?.assets ? `تم ترحيل إهلاك ${r.assets} أصل بإجمالي ${money(r.total)}` : "لا أصول مستحقة للإهلاك");
            fa.reload();
          } catch (e) { toast((e as Error).message, "error"); }
        }}>🧮 إهلاك الشهر</button>
      </div>
      <Alert>{fa.error}</Alert>
      {fa.loading && !list.length ? <Loading /> : list.length ? (
        <div className="table-wrap">
          <table>
            <thead><tr><th>الكود</th><th>الاسم</th><th>النوع</th><th>التكلفة</th><th>القيمة الدفترية</th><th>العمر</th><th></th></tr></thead>
            <tbody>
              {list.map((a) => (
                <tr key={a.id}>
                  <td dir="ltr">{a.code}</td><td>{a.name}</td><td>{a.asset_type}</td>
                  <td className="num">{money(a.cost)}</td><td className="num">{money(a.current_book_value)}</td>
                  <td className="num">{a.useful_life_years}</td>
                  <td>
                    <button className="btn btn-sm" onClick={() => depreciate(a)} disabled={!a.is_active}>إهلاك</button>{" "}
                    <button className="btn btn-sm" onClick={() => dispose(a)} disabled={!a.is_active}>استبعاد</button>{" "}
                    <button className="btn-delete" onClick={() => remove(a)}>حذف</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Empty>لا توجد أصول</Empty>}
      {open && (
        <Modal title="إضافة أصل" onClose={() => setOpen(false)} wide>
          <form onSubmit={submit}>
            <Alert>{error}</Alert>
            <div className="form-grid">
              <Field label="الكود" hint="اتركه فارغًا للتوليد التلقائي"><input dir="ltr" value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} /></Field>
              <Field label="الاسم"><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required /></Field>
              <Field label="نوع الأصل"><input value={form.asset_type} onChange={(e) => setForm({ ...form, asset_type: e.target.value })} required /></Field>
              <Field label="تاريخ الشراء"><input type="date" value={form.purchase_date} onChange={(e) => setForm({ ...form, purchase_date: e.target.value })} required /></Field>
            </div>
            <div className="form-grid">
              <Field label="التكلفة"><input type="number" step="0.01" value={form.cost} onChange={(e) => setForm({ ...form, cost: e.target.value })} required /></Field>
              <Field label="القيمة الدفترية"><input type="number" step="0.01" value={form.current_book_value} onChange={(e) => setForm({ ...form, current_book_value: e.target.value })} required /></Field>
              <Field label="طريقة الإهلاك"><input value={form.depreciation_method} onChange={(e) => setForm({ ...form, depreciation_method: e.target.value })} required /></Field>
              <Field label="العمر (سنوات)"><input type="number" value={form.useful_life_years} onChange={(e) => setForm({ ...form, useful_life_years: e.target.value })} required /></Field>
              <Field label="القيمة المتبقية"><input type="number" step="0.01" value={form.salvage_value} onChange={(e) => setForm({ ...form, salvage_value: e.target.value })} /></Field>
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
