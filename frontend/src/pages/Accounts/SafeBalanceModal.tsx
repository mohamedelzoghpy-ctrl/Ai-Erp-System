/** نافذة رصيد الخزينة — كشف حركات الخزينة مع الطباعة (مقسّم من Accounts.tsx). */
import { useState } from "react";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { dateOnly, money } from "../../format";
import { useFetch } from "../../hooks";
import type { AccountStatementOut } from "../../types";
import { Alert, Empty, Loading, Modal } from "../../ui";

export function SafeBalanceModal({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const [safeId, setSafeId] = useState<number | "">("");
  const safes = useFetch(() => api.get<{ id: number; name: string; code: string; balance: string; is_active: boolean }[]>("/safes"), "safe-balance-safes");
  // كشف من دفتر الأستاذ: يشمل حركات السندات والشيكات وكل ما يمس الخزينة
  const list = useFetch(
    () => (safeId === "" ? Promise.resolve(null) : api.get<AccountStatementOut>(`/safes/${safeId}/statement`)),
    `safe-balance-${safeId}`
  );
  const selSafe = (safes.data ?? []).find((s) => s.id === safeId) ?? null;
  const stmt = list.data ?? null;

  const printNow = () => {
    if (!stmt) return;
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
    w.document.write(`<!doctype html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>${t("كشف حركة الخزينة")}</title>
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
      <h1>${t("كشف حركة الخزينة")} — ${stmt.account_name}</h1>
      <h2>${t("الكود: ")}${stmt.account_code} · ${t("الرصيد الحالي: ")}${money(stmt.closing)}</h2>
      <table>
        <thead><tr>
          <th>${t("القيد")}</th><th>${t("التاريخ")}</th><th>${t("البيان")}</th><th>${t("المرجع")}</th><th>${t("داخل")}</th><th>${t("خارج")}</th><th>${t("الرصيد")}</th>
        </tr></thead>
        <tbody>${rowsHtml || `<tr><td colspan="7">${t("لا توجد حركات على هذه الخزينة")}</td></tr>`}</tbody>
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
    <Modal title={t("💰 رصيد الخزينة")} onClose={onClose} wide>
      <div style={{ marginBottom: 10, display: "flex", gap: 8 }}>
        <select value={String(safeId)} onChange={(e) => setSafeId(e.target.value === "" ? "" : Number(e.target.value))} style={{ flex: 1 }}>
          <option value="">{t("— اختر الخزينة —")}</option>
          {(safes.data ?? []).map((s) => (
            <option key={s.id} value={s.id}>{s.name}</option>
          ))}
        </select>
        <button className="btn-print pill-lg" onClick={printNow} disabled={!stmt}>{t("طباعة")}</button>
      </div>
      {selSafe && (
        <div className="card card-pad" style={{ marginBottom: 10, display: "flex", gap: 24, flexWrap: "wrap" }}>
          <span>{t("الخزينة: ")}<b>{selSafe.name}</b></span>
          <span>{t("الكود: ")}<span dir="ltr">{selSafe.code}</span></span>
          <span>{t("الرصيد الحالي: ")}<b>{money(selSafe.balance)}</b></span>
        </div>
      )}
      <Alert>{list.error}</Alert>
      <div className="table-wrap">
        {list.loading && safeId !== "" && !stmt ? (
          <Loading />
        ) : stmt && stmt.lines.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>{t("القيد")}</th>
                <th>{t("التاريخ")}</th>
                <th>{t("البيان")}</th>
                <th>{t("المرجع")}</th>
                <th className="num">{t("داخل")}</th>
                <th className="num">{t("خارج")}</th>
                <th className="num">{t("الرصيد")}</th>
              </tr>
            </thead>
            <tbody>
              {stmt.lines.map((l) => (
                <tr key={`${l.entry_id}-${l.debit}-${l.credit}`}>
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
                <td colSpan={4} className="num">{t("الإجمالي")}</td>
                <td className="num">{money(stmt.total_debit)}</td>
                <td className="num">{money(stmt.total_credit)}</td>
                <td className="num">{money(stmt.closing)}</td>
              </tr>
            </tfoot>
          </table>
        ) : (
          <Empty>{safeId === "" ? t("اختر خزينة لعرض رصيدها وحركتها.") : t("لا توجد حركات على هذه الخزينة.")}</Empty>
        )}
      </div>
    </Modal>
  );
}

