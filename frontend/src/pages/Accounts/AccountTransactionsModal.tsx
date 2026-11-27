/** نافذة معاملات الخزينة أو البنك — كشف مدين/دائن لفترة مع طباعة (مقسّم من Accounts.tsx). */
import { useState } from "react";
import { api, qs } from "../../api";
import { useI18n } from "../../i18n";
import { dateOnly, money } from "../../format";
import { useFetch } from "../../hooks";
import type { AccountStatementOut } from "../../types";
import { Alert, Empty, Loading, Modal } from "../../ui";
import { today } from "./shared";

export function AccountTransactionsModal({ kind, onClose }: { kind: "safe" | "bank"; onClose: () => void }) {
  const isSafe = kind === "safe";
  const { t } = useI18n();
  const [accId, setAccId] = useState<number | "">("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const accounts = useFetch(() => api.get<{ id: number; name: string; code: string; balance: string; is_active: boolean }[]>(isSafe ? "/safes" : "/banks"), `acct-tx-${kind}`);
  const list = useFetch(
    () => (accId === "" ? Promise.resolve(null) : api.get<AccountStatementOut>(`/${isSafe ? "safes" : "banks"}/${accId}/statement?${qs({ date_from: from, date_to: to })}`)),
    `acct-stmt-${kind}-${accId}-${from}-${to}`
  );
  const stmt = list.data ?? null;
  const valid = !from || !to || from <= to;
  const entityLabel = isSafe ? t("الخزينة") : t("البنك");

  const printNow = () => {
    if (!stmt || !valid) return;
    const f = document.createElement("iframe"); f.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;"; document.body.appendChild(f); const w = f.contentWindow;
    if (!w) return;
    const rowsHtml = stmt.lines.map((l) => `
      <tr>
        <td>${l.entry_id}</td>
        <td>${dateOnly(l.date)}</td>
        <td>${l.description ?? "—"}</td>
        <td>${l.reference ?? "—"}</td>
        <td class="num">${Number(l.debit) ? money(l.debit) : "—"}</td>
        <td class="num">${Number(l.credit) ? money(l.credit) : "—"}</td>
        <td class="num">${money(l.balance)}</td>
      </tr>`).join("");
    w.document.write(`<!doctype html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>${t("كشف معاملات ")}${entityLabel}</title>
      <style>
        body { font-family: Tahoma, Arial, sans-serif; padding: 16px; }
        h1 { text-align: center; font-size: 20px; }
        h2 { text-align: center; font-weight: normal; font-size: 14px; color: #444; }
        table { width: 100%; border-collapse: collapse; margin-top: 12px; }
        th, td { border: 1px solid #999; padding: 6px 8px; text-align: center; font-size: 12px; }
        th { background: #eee; }
        .num { text-align: center; }
        tfoot td { font-weight: bold; background: #f3f4f6; }
      </style></head><body>
      <h1>${t("كشف معاملات ")}${entityLabel} — ${stmt.account_name}</h1>
      <h2>${t("الفترة: ")}${from ? dateOnly(from) : t("البداية")} — ${to ? dateOnly(to) : dateOnly(today())} · ${t("الكود: ")}${stmt.account_code}</h2>
      <p style="text-align:center; font-size:14px;">${t("رصيد ما قبل الفترة: ")}<b>${money(stmt.opening)}</b> · ${t("الرصيد الختامي: ")}<b>${money(stmt.closing)}</b></p>
      <table>
        <thead><tr>
          <th>${t("القيد")}</th><th>${t("التاريخ")}</th><th>${t("البيان")}</th><th>${t("المرجع")}</th><th>${t("داخل")}</th><th>${t("خارج")}</th><th>${t("الرصيد")}</th>
        </tr></thead>
        <tbody>${rowsHtml || `<tr><td colspan="7">${t("لا توجد حركات في هذه الفترة")}</td></tr>`}</tbody>
        <tfoot><tr>
          <td colspan="4">${t("الإجمالي")}</td>
          <td class="num">${money(stmt.total_debit)}</td>
          <td class="num">${money(stmt.total_credit)}</td>
          <td class="num">${money(stmt.closing)}</td>
        </tr></tfoot>
      </table>
            </body></html>`);
    w.document.close(); w.focus(); setTimeout(() => { try { w.print(); } catch { /* ignore */ } }, 400); w.addEventListener("afterprint", () => setTimeout(() => f.remove(), 500)); setTimeout(() => f.remove(), 120000);
  };

  return (
    <Modal title={isSafe ? t("🧾 معاملات الخزينة") : t("🧾 معاملات البنك")} onClose={onClose} wide>
      <div style={{ marginBottom: 10, display: "flex", gap: 8, flexWrap: "wrap" }}>
        <select value={String(accId)} onChange={(e) => setAccId(e.target.value === "" ? "" : Number(e.target.value))} style={{ flex: 1, minWidth: 180 }}>
          <option value="">{t("— اختر ")}{entityLabel} —</option>
          {(accounts.data ?? []).map((a) => (
            <option key={a.id} value={a.id}>{a.name}</option>
          ))}
        </select>
        <label className="range-field">
          <span className="field-label">{t("من تاريخ")}</span>
          <input type="date" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} />
        </label>
        <label className="range-field">
          <span className="field-label">{t("إلى تاريخ")}</span>
          <input type="date" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} />
        </label>
        <button className="btn-print pill-lg" onClick={printNow} disabled={!stmt || !valid}>{t("طباعة")}</button>
      </div>
      {!valid && <Alert>{t("تاريخ البداية يجب ألا يتجاوز تاريخ النهاية.")}</Alert>}
      {stmt && (
        <div className="card card-pad" style={{ marginBottom: 10, display: "flex", gap: 24, flexWrap: "wrap" }}>
          <span>{entityLabel}: <b>{stmt.account_name}</b></span>
          <span>{t("رصيد ما قبل الفترة: ")}<b>{money(stmt.opening)}</b></span>
          <span>{t("الرصيد الختامي: ")}<b>{money(stmt.closing)}</b></span>
        </div>
      )}
      <Alert>{list.error}</Alert>
      <div className="table-wrap">
        {list.loading && accId !== "" && !stmt ? (
          <Loading />
        ) : stmt && stmt.lines.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>القيد</th>
                <th>التاريخ</th>
                <th>البيان</th>
                <th>المرجع</th>
                <th className="num">داخل</th>
                <th className="num">خارج</th>
                <th className="num">الرصيد</th>
              </tr>
            </thead>
            <tbody>
              {stmt.lines.map((l) => (
                <tr key={`${l.entry_id}-${l.date}-${l.debit}-${l.credit}`}>
                  <td dir="ltr">JE-{l.entry_id}</td>
                  <td>{dateOnly(l.date)}</td>
                  <td>{l.description ?? "—"}</td>
                  <td dir="ltr">{l.reference ?? "—"}</td>
                  <td className="num">{Number(l.debit) ? money(l.debit) : "—"}</td>
                  <td className="num">{Number(l.credit) ? money(l.credit) : "—"}</td>
                  <td className="num">{money(l.balance)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <td colSpan={4} className="num">الإجمالي</td>
                <td className="num">{money(stmt.total_debit)}</td>
                <td className="num">{money(stmt.total_credit)}</td>
                <td className="num">{money(stmt.closing)}</td>
              </tr>
            </tfoot>
          </table>
        ) : (
          <Empty>{accId === "" ? `اختر ${entityLabel} وحدد الفترة لعرض معاملاتها.` : "لا توجد معاملات في هذه الفترة."}</Empty>
        )}
      </div>
    </Modal>
  );
}

