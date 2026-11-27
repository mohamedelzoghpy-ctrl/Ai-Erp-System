/** المحاسبة — دفتر الأستاذ (مقسّم من Accounting.tsx). */
import { useState } from "react";
import { api } from "../../api";
import { money } from "../../format";
import { useFetch } from "../../hooks";
import type { ChartAccount } from "../../types";
import { Alert, Empty, Field, Loading } from "../../ui";

// ============================================================ General Ledger tab
export function LedgerTab() {
  const [accountId, setAccountId] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const coa = useFetch(() => api.get<ChartAccount[]>("/chart-of-accounts"), "coa3");
  const statement = useFetch(
    () => (accountId
      ? api.get<any>(`/reports/financial/general-ledger/statement?account_id=${accountId}${from ? `&date_from=${from}` : ""}${to ? `&date_to=${to}` : ""}`)
      : Promise.resolve(null)),
    `gl-st-${accountId}-${from}-${to}`,
  );
  const url = accountId ? `/general-ledger/account/${accountId}` : "/general-ledger";
  const gl = useFetch(() => api.get<any[]>(url), `gl-${accountId}-${from}-${to}`);
  const list = gl.data ?? [];
  const accounts = coa.data ?? [];
  const st = statement.data;
  const qs = `account_id=${accountId}${from ? `&date_from=${from}` : ""}${to ? `&date_to=${to}` : ""}`;
  return (
    <>
      <div className="page-actions" style={{ marginBottom: 12, display: "flex", gap: 10, flexWrap: "wrap", alignItems: "end" }}>
        <Field label="الحساب" hint="اختر حسابًا لكشف أستاذ برصيد افتتاحي وحركة برصيد جاري متسلسل.">
          <select value={accountId} onChange={(e) => setAccountId(e.target.value)}>
            <option value="">— جميع الحسابات —</option>
            {accounts.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
          </select>
        </Field>
        <Field label="من تاريخ">
          <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
        </Field>
        <Field label="إلى تاريخ">
          <input type="date" value={to} onChange={(e) => setTo(e.target.value)} />
        </Field>
        {accountId && (
          <div style={{ display: "flex", gap: 6, paddingBottom: 4 }}>
            <button className="btn btn-sm" onClick={() => void api.download(`/reports/financial/general-ledger/statement/xlsx?${qs}`, "general-ledger-statement.xlsx")}>⬇️ Excel</button>
            <button className="btn-print" title="طباعة PDF" onClick={() => void api.printPdf(`/reports/financial/general-ledger/statement/pdf?${qs}`)}>PDF</button>
          </div>
        )}
      </div>
      <Alert>{gl.error || statement.error}</Alert>
      {accountId && st ? (
        <>
          <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginBottom: 12 }}>
            {[
              ["الافتتاحي", st.opening],
              ["إجمالي مدين", st.totals.debit],
              ["إجمالي دائن", st.totals.credit],
              ["الختامي", st.totals.closing],
            ].map(([label, value]: any) => (
              <div key={label} style={{ flex: "1 1 150px", border: "1px solid var(--border)", borderRadius: 10, padding: "10px 14px" }}>
                <div style={{ fontSize: 12, color: "var(--muted, #64748b)" }}>{label}</div>
                <div className="num" style={{ fontWeight: 800, fontSize: 17 }}>{money(value)}</div>
              </div>
            ))}
          </div>
          <div className="table-wrap">
            <table>
              <thead><tr><th>التاريخ</th><th>القيد</th><th>البيان</th><th>المرجع</th><th className="num">مدين</th><th className="num">دائن</th><th className="num">الرصيد</th></tr></thead>
              <tbody>
                {st.rows.map((row: any, i: number) => (
                  <tr key={i}>
                    <td>{row.date}</td>
                    <td dir="ltr">#{row.entry_id}</td>
                    <td>{row.description}</td>
                    <td dir="ltr">{row.reference ?? "—"}</td>
                    <td className="num">{money(row.debit)}</td>
                    <td className="num">{money(row.credit)}</td>
                    <td className="num" style={{ fontWeight: 700 }}>{money(row.running)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : gl.loading && !list.length ? <Loading /> : list.length ? (
        <div className="table-wrap">
          <table>
            <thead><tr><th>التاريخ</th><th>الوصف</th><th>الحساب</th><th className="num">مدين</th><th className="num">دائن</th><th>مركز</th></tr></thead>
            <tbody>
              {list.map((e: any, i: number) => (
                <tr key={i}>
                  <td>{e.date}</td><td>{e.description}</td><td>{e.account_code} — {e.account_name}</td>
                  <td className="num">{money(e.debit)}</td><td className="num">{money(e.credit)}</td>
                  <td>{e.cost_center ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Empty>لا توجد حركات</Empty>}
    </>
  );
}
