/** كشف حساب العميل أو المورد — فترة وطباعة وتنزيل PDF/Excel (مقسّم من Accounts.tsx). */
import { useState } from "react";
import { api, qs } from "../../api";
import { balanceNote, dateOnly, money } from "../../format";
import { useAction, useFetch } from "../../hooks";
import type { Statement } from "../../types";
import { Alert, Empty, Loading, Modal } from "../../ui";
import { pathOf, type PartyKind } from "./shared";

// ------------------------------------------------------------ account statement
export function StatementDialog({ kind, partyId, partyName, onClose }: { kind: PartyKind; partyId: number; partyName: string; onClose: () => void }) {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const download = useAction();
  const valid = !from || !to || from <= to;
  const q = qs({ date_from: from, date_to: to });
  const base = `/${pathOf(kind)}/${partyId}/statement`;
  const data = useFetch(() => (valid ? api.get<Statement>(`${base}${q}`) : Promise.resolve(null)), `st-${kind}-${partyId}${q}${valid}`);
  const s = data.data;
  const chargeLabel = kind === "customer" ? "مدين" : "مشتريات (له)";
  const payLabel = kind === "customer" ? "دائن" : "مدفوعات";

  return (
    <Modal title={`كشف حساب — ${partyName}`} onClose={onClose} wide>
      <div className="range-bar" style={{ marginBottom: 12 }}>
        <label className="range-field">
          <span className="field-label">من تاريخ</span>
          <input type="date" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} />
        </label>
        <label className="range-field">
          <span className="field-label">إلى تاريخ</span>
          <input type="date" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} />
        </label>
        <div className="range-presets">
          <button className="btn btn-sm btn-primary" disabled={download.busy || !valid} onClick={() => void download.run(() => api.download(`${base}/pdf${q}`, `statement-${partyId}.pdf`))}>
            ⬇ PDF
          </button>
          <button className="btn btn-sm btn-primary" disabled={download.busy || !valid} onClick={() => void download.run(() => api.download(`${base}/xlsx${q}`, `statement-${partyId}.xlsx`))}>
            ⬇ Excel
          </button>
          <button className="btn-print pill-lg" disabled={download.busy || !valid} onClick={() => void download.run(() => api.printPdf(`${base}/pdf${q}`))}>
            طباعة
          </button>
        </div>
      </div>
      {!valid && <Alert>تاريخ البداية يجب ألا يتجاوز تاريخ النهاية.</Alert>}
      <Alert>{data.error || download.error}</Alert>
      {data.loading && !s ? (
        <Loading />
      ) : (
        s && (
          <>
            <div className="table-wrap" style={{ maxHeight: "50vh", overflow: "auto" }}>
              <table>
                <thead>
                  <tr>
                    <th>التاريخ</th>
                    <th>المرجع</th>
                    <th>البيان</th>
                    <th className="num">{chargeLabel}</th>
                    <th className="num">{payLabel}</th>
                    <th className="num">الرصيد</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td colSpan={5}>
                      <b>رصيد افتتاحي{s.date_from ? ` (قبل ${dateOnly(s.date_from)})` : ""}</b>
                    </td>
                    <td className="num">
                      <b>{money(s.opening)}</b>
                    </td>
                  </tr>
                  {s.lines.length === 0 && (
                    <tr>
                      <td colSpan={6}>
                        <Empty>لا حركات في هذه الفترة</Empty>
                      </td>
                    </tr>
                  )}
                  {s.lines.map((l, i) => (
                    <tr key={i}>
                      <td>{dateOnly(l.date)}</td>
                      <td dir="ltr">{l.ref}</td>
                      <td>{l.description}</td>
                      <td className="num">{Number(l.charge) ? money(l.charge) : ""}</td>
                      <td className="num">{Number(l.payment) ? money(l.payment) : ""}</td>
                      <td className="num">{money(l.balance)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p style={{ marginBottom: 0 }}>
              {chargeLabel}: <b>{money(s.total_charges)}</b> · {payLabel}: <b>{money(s.total_payments)}</b> · الرصيد الختامي: <b>{money(s.closing)}</b> ({balanceNote(kind, s.closing)})
            </p>
          </>
        )
      )}
    </Modal>
  );
}

