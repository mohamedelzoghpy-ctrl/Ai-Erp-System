/** بطاقة العملات وأسعار الصرف — إضافة وتحديث وحذف العملات (مقسّم من CompanyAdmin.tsx). */
import { useState } from "react";
import { api } from "../../api";
import { toast } from "../../toast";
import { useFetch } from "../../hooks";
import { money } from "../../format";
import { Field } from "../../ui";

/** العملات وأسعار الصرف: إضافة عملة وتحديث السعر من الجدول وحذف/إيقاف. */
export function CurrenciesCard({ busy, platform }: { busy: boolean; platform: boolean }) {
  const [curTick, setCurTick] = useState(0);
  const currencies = useFetch(
    () => (platform ? Promise.resolve([]) : api.get<any[]>("/currencies")),
    `admin-currencies-${curTick}`,
  );
  const [newCur, setNewCur] = useState({ code: "", name: "", rate: "" });
  return (
    <div className="card" style={{ padding: 20, marginBottom: 16 }}>
      <h2 style={{ margin: "0 0 12px" }}>💱 العملات وأسعار الصرف</h2>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "end", marginBottom: 12 }}>
        <Field label="الرمز (3 أحرف)"><input dir="ltr" maxLength={3} value={newCur.code} placeholder="USD" onChange={(e) => setNewCur({ ...newCur, code: e.target.value.toUpperCase() })} style={{ width: 80 }} /></Field>
        <Field label="الاسم"><input value={newCur.name} placeholder="دولار أمريكي" onChange={(e) => setNewCur({ ...newCur, name: e.target.value })} /></Field>
        <Field label="السعر (جنيه)"><input dir="ltr" type="number" step="0.000001" min={0.000001} value={newCur.rate} placeholder="48.50" onChange={(e) => setNewCur({ ...newCur, rate: e.target.value })} style={{ width: 110 }} /></Field>
        <button className="btn btn-primary" disabled={busy} onClick={async () => {
          try {
            await api.post("/currencies", { code: newCur.code, name: newCur.name, rate: newCur.rate });
            setNewCur({ code: "", name: "", rate: "" });
            setCurTick((t) => t + 1);
          } catch (err) { toast((err as Error).message, "error"); }
        }}>+ إضافة عملة</button>
      </div>
      <div className="table-wrap">
        <table>
          <thead><tr><th>الرمز</th><th>الاسم</th><th>السعر الحالي (جنيه)</th><th>تحديث السعر</th><th></th></tr></thead>
          <tbody>
            {(currencies.data ?? []).map((cur: any) => (
              <tr key={cur.id}>
                <td dir="ltr">{cur.code}</td>
                <td>{cur.name}</td>
                <td className="num">{money(cur.rate)}</td>
                <td>
                  <input dir="ltr" type="number" step="0.000001" min={0.000001} defaultValue={String(cur.rate)}
                    style={{ width: 110 }} onBlur={async (e) => {
                      if (Number(e.target.value) && Number(e.target.value) !== Number(cur.rate)) {
                        try { await api.patch(`/currencies/${cur.id}/rate`, { rate: e.target.value }); setCurTick((t) => t + 1); }
                        catch (err) { toast((err as Error).message, "error"); }
                      }
                    }} />
                </td>
                <td><button className="btn-delete" onClick={async () => {
                  if (!confirm(`إيقاف/حذف ${cur.code}؟`)) return;
                  try { await api.del(`/currencies/${cur.id}`); setCurTick((t) => t + 1); } catch (err) { toast((err as Error).message, "error"); }
                }}>حذف</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
