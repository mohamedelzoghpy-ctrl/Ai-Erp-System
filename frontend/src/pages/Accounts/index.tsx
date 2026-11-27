/** المدفوعات والشيكات — غلاف الشاشة: أزرار السندات وفلاتر الكشوفات والجداول (بعد تقسيم الملف الأصلي). */
export { PaymentDialog } from "./PaymentDialog";
export { StatementDialog } from "./StatementDialog";
export { today } from "./shared";
export type { PartyKind } from "./shared";
import { useState } from "react";
import { api, qs } from "../../api";
import { useAuth } from "../../auth";
import { useI18n } from "../../i18n";
import { chequeStatusLabel, dateOnly, methodLabel, money } from "../../format";
import { useAction, useFetch, usePagedList } from "../../hooks";
import type { Cheque, ChequeDirection, ChequeStatus, Payment, PaymentCategory } from "../../types";
import { Alert, Empty, Loading, PageHeader, Pager } from "../../ui";
import { printDoc, today, type FilterDoc } from "./shared";
import { AccountTransactionsModal } from "./AccountTransactionsModal";
import { ChequeDialog } from "./ChequeDialog";
import { ChequesTable } from "./ChequesTable";
import { DocPreviewModal } from "./DocPreviewModal";
import { PaymentDialog } from "./PaymentDialog";
import { PortfolioModal } from "./PortfolioModal";
import { SafeBalanceModal } from "./SafeBalanceModal";

// ------------------------------------------------------------ payments list page
export default function Payments() {
  const { isManager } = useAuth();
  const { t } = useI18n();
  const [showReceiptDialog, setShowReceiptDialog] = useState(false);
  const [showPaymentDialog, setShowPaymentDialog] = useState(false);
  const [chequeDialog, setChequeDialog] = useState<null | ChequeDirection>(null);
  const [showPortfolio, setShowPortfolio] = useState(false);
  const [showSafeBalance, setShowSafeBalance] = useState(false);
  const [txModal, setTxModal] = useState<null | "safe" | "bank">(null);
  // فلاتر السندات والخزينة
  const [docKindV, setDocKindV] = useState<"" | "receipt" | "payment">("");
  const [subTypeV, setSubTypeV] = useState(""); // بند السند
  const [branchFilterV, setBranchFilterV] = useState<number | "">("");
  const [safeFilter, setSafeFilter] = useState<number | "">("");
  const [fromV, setFromV] = useState("");
  const [toV, setToV] = useState("");
  // فلاتر الشيكات والبنوك
  const [docKindC, setDocKindC] = useState<"" | "cheque-received" | "cheque-issued">("");
  const [statusC, setStatusC] = useState<ChequeStatus | "">("");
  const [branchFilterC, setBranchFilterC] = useState<number | "">("");
  const [bankFilter, setBankFilter] = useState<number | "">("");
  const [fromC, setFromC] = useState("");
  const [toC, setToC] = useState("");
  const action = useAction();
  const validV = !fromV || !toV || fromV <= toV;
  const list = usePagedList<Payment>("/payments", validV ? { kind: docKindV, category_id: subTypeV, branch_id: branchFilterV, safe_id: safeFilter, date_from: fromV, date_to: toV } : { kind: docKindV, limit: 1 });
  const filterCategories = useFetch(
    () => (docKindV ? api.get<PaymentCategory[]>(`/payment-categories?kind=${docKindV}`) : Promise.resolve([])),
    `filter-cats-${docKindV}`
  );
  const filterBranchesV = useFetch(() => api.get<{ id: number; name: string; is_active: boolean }[]>("/company/branches"), "filter-branches-v");
  const filterBranchesC = useFetch(() => api.get<{ id: number; name: string; is_active: boolean }[]>("/company/branches"), "filter-branches-c");
  // خزائن الفرع المختار فقط — وكل الفروع لما الفرع «الكل»
  const filterSafes = useFetch(
    () => api.get<{ id: number; name: string; is_active: boolean }[]>(`/safes${branchFilterV ? `?branch_id=${branchFilterV}` : ""}`),
    `filter-safes-${branchFilterV}`
  );
  // بنوك الفرع المختار فقط — وكل الفروع لما الفرع «الكل»
  const filterBanks = useFetch(
    () => api.get<{ id: number; name: string; is_active: boolean }[]>(`/banks${branchFilterC ? `?branch_id=${branchFilterC}` : ""}`),
    `filter-banks-${branchFilterC}`
  );
  const [previewDoc, setPreviewDoc] = useState<FilterDoc | null>(null);
  const runV = useAction(); // معاينة/طباعة كشف السندات
  const runC = useAction(); // معاينة/طباعة كشف الشيكات

  const fetchVoucherDoc = async (): Promise<FilterDoc> => {
    const rows = await api.get<Payment[]>(`/payments?${qs({ kind: docKindV || undefined, category_id: subTypeV || undefined, branch_id: branchFilterV || undefined, safe_id: safeFilter || undefined, date_from: fromV || undefined, date_to: toV || undefined, limit: 500 })}`);
    const catName = docKindV ? (filterCategories.data ?? []).find((c) => String(c.id) === subTypeV)?.name ?? "" : "";
    const branchName = (filterBranchesV.data ?? []).find((b) => String(b.id) === String(branchFilterV))?.name ?? "";
    const safeName = (filterSafes.data ?? []).find((s) => String(s.id) === String(safeFilter))?.name ?? "";
    const total = rows.filter((p) => p.status === "posted").reduce((s, p) => s + Number(p.amount), 0);
    return {
      title: "كشف السندات",
      subtitle: `${docKindV ? (docKindV === "receipt" ? "سند قبض" : "سند صرف") : "كل السندات"} · ${catName ? `البند: ${catName}` : "كل الأنواع"} · ${branchName ? `الفرع: ${branchName}` : "كل الفروع"} · ${safeName ? `الخزينة: ${safeName}` : "كل الخزائن"} · الفترة: ${fromV ? dateOnly(fromV) : "البداية"} — ${toV ? dateOnly(toV) : dateOnly(today())}`,
      headers: ["الرقم", "التاريخ", "النوع", "اسم الفرع", "الطرف", "البند", "المبلغ", "الطريقة", "الحالة"],
      rows: rows.map((p) => [
        `${p.kind === "receipt" ? "RC" : "PY"}-${p.id}`,
        dateOnly(p.paid_on),
        p.kind === "receipt" ? "قبض" : "دفع",
        p.safe_branch_name ?? "—",
        p.party_name ?? "—",
        p.category_name ?? "—",
        money(p.amount),
        methodLabel(p.method),
        p.status === "posted" ? "مرحّل" : "ملغى",
      ]),
      totalLabel: "إجمالي مبالغ السندات المرحّلة",
      total: money(total),
    };
  };

  const fetchChequeDoc = async (): Promise<FilterDoc> => {
    const rows = await api.get<Cheque[]>(`/cheques?${qs({ direction: docKindC === "cheque-received" ? "received" : docKindC === "cheque-issued" ? "issued" : undefined, status: statusC || undefined, bank_id: bankFilter || undefined, branch_id: branchFilterC || undefined, date_from: fromC || undefined, date_to: toC || undefined })}`);
    const statusName = statusC ? chequeStatusLabel(statusC) : "";
    const branchName = (filterBranchesC.data ?? []).find((b) => String(b.id) === String(branchFilterC))?.name ?? "";
    const bankName = (filterBanks.data ?? []).find((b) => String(b.id) === String(bankFilter))?.name ?? "";
    const total = rows.reduce((s, c) => s + Number(c.amount), 0);
    return {
      title: "كشف الشيكات",
      subtitle: `${docKindC ? (docKindC === "cheque-received" ? "شيكات مقبوضة" : "شيكات مصروفة") : "كل الشيكات"} · ${statusName ? `الحالة: ${statusName}` : "كل الحالات"} · ${branchName ? `الفرع: ${branchName}` : "كل الفروع"} · ${bankName ? `البنك: ${bankName}` : "كل البنوك"} · الفترة: ${fromC ? dateOnly(fromC) : "البداية"} — ${toC ? dateOnly(toC) : dateOnly(today())}`,
      headers: ["الرقم", "الاتجاه", "اسم الفرع", "رقم الشيك", "البنك", "الطرف", "تاريخ الشيك", "الاستحقاق", "المبلغ", "الحالة"],
      rows: rows.map((c) => [
        `${c.direction === "received" ? "IN" : "OUT"}-${c.id}`,
        c.direction === "received" ? "مقبوض" : "مصروف",
        c.bank_branch_name ?? "—",
        c.number,
        c.bank_name ?? "—",
        c.party_name ?? "—",
        dateOnly(c.cheque_date),
        c.due_date ? dateOnly(c.due_date) : "—",
        money(c.amount),
        chequeStatusLabel(c.status),
      ]),
      totalLabel: "عدد الشيكات / إجمالي المبالغ",
      total: `${rows.length} · ${money(total)}`,
    };
  };

  const voidIt = (p: Payment) => {
    if (!confirm(`إلغاء ${p.kind === "receipt" ? "سند القبض" : "سند الدفع"} RC/PY-${p.id} بمبلغ ${money(p.amount)}؟ لا يمكن التراجع.`)) return;
    void action.run(async () => {
      await api.post(`/payments/${p.id}/void`);
      list.reload();
    });
  };

  return (
    <>
      <PageHeader title={t("accounts.title")} />
      <div className="card" style={{ padding: 14, marginBottom: 16, display: "flex", flexDirection: "column", gap: 8 }}>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button className="btn btn-primary" style={{ minWidth: 160, textAlign: "center" }} onClick={() => setShowReceiptDialog(true)}>+ {t("accounts.receipt")}</button>
          <button className="btn btn-primary" style={{ minWidth: 160, textAlign: "center" }} onClick={() => setShowPaymentDialog(true)}>+ {t("accounts.payment")}</button>
          <button className="btn" style={{ minWidth: 160, textAlign: "center" }} onClick={() => setTxModal("safe")}>🧾 معاملات الخزينة</button>
          <button className="btn" style={{ minWidth: 160, textAlign: "center" }} onClick={() => setShowSafeBalance(true)}>💰 رصيد الخزينة</button>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button className="btn btn-primary" style={{ minWidth: 160, textAlign: "center" }} onClick={() => setChequeDialog("received")}>+ استلام شيك</button>
          <button className="btn btn-primary" style={{ minWidth: 160, textAlign: "center" }} onClick={() => setChequeDialog("issued")}>+ صرف شيك</button>
          <button className="btn" style={{ minWidth: 160, textAlign: "center" }} onClick={() => setTxModal("bank")}>🧾 معاملات البنك</button>
          <button className="btn" style={{ minWidth: 160, textAlign: "center" }} onClick={() => setShowPortfolio(true)}>📁 حافظة الشيكات</button>
        </div>
      </div>
      {/* تصنيفات الخزينة — إطار مستقل */}
      <div className="card" style={{ padding: 16, marginBottom: 16 }}>
        <h3 style={{ margin: "0 0 12px", fontSize: 16 }}>🗂️ تصنيفات الخزينة</h3>
        <div className="range-bar" style={{ marginBottom: 12, flexWrap: "wrap", gap: 10 }}>
        <label className="range-field">
          <span className="field-label">السند</span>
          <select value={docKindV} onChange={(e) => { setDocKindV(e.target.value as typeof docKindV); setSubTypeV(""); }}>
            <option value="">الكل</option>
            <option value="receipt">سند قبض</option>
            <option value="payment">سند صرف</option>
          </select>
        </label>
        <label className="range-field">
          <span className="field-label">نوع السند</span>
          <select value={subTypeV} onChange={(e) => setSubTypeV(e.target.value)} disabled={docKindV === ""}>
            {docKindV === "" ? (
              <option value="">—</option>
            ) : (
              <>
                <option value="">الكل</option>
                {(filterCategories.data ?? []).map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
              </>
            )}
          </select>
        </label>
        <label className="range-field">
          <span className="field-label">اسم الفرع</span>
          <select value={String(branchFilterV)} onChange={(e) => { setBranchFilterV(e.target.value === "" ? "" : Number(e.target.value)); setSafeFilter(""); }}>
            <option value="">الكل</option>
            {(filterBranchesV.data ?? []).map((b) => (
              <option key={b.id} value={b.id}>{b.name}</option>
            ))}
          </select>
        </label>
        <label className="range-field">
          <span className="field-label">اسم الخزينة</span>
          <select value={String(safeFilter)} onChange={(e) => setSafeFilter(e.target.value === "" ? "" : Number(e.target.value))}>
            <option value="">الكل</option>
            {(filterSafes.data ?? []).map((s) => (
              <option key={s.id} value={s.id}>{s.name}</option>
            ))}
          </select>
        </label>
        <label className="range-field">
          <span className="field-label">من تاريخ</span>
          <input type="date" value={fromV} max={toV || undefined} onChange={(e) => setFromV(e.target.value)} />
        </label>
        <label className="range-field">
          <span className="field-label">إلى تاريخ</span>
          <input type="date" value={toV} min={fromV || undefined} onChange={(e) => setToV(e.target.value)} />
        </label>
        </div>
        <div className="range-bar" style={{ marginBottom: 12, flexWrap: "wrap", gap: 10, alignItems: "flex-end" }}>
        <div style={{ display: "flex", gap: 6, marginInlineStart: "auto" }}>
          <button className="btn-view" onClick={() => void runV.run(async () => setPreviewDoc(await fetchVoucherDoc()))} disabled={runV.busy}>{t("معاينة")}</button>
          <button className="btn-print pill-lg" onClick={() => void runV.run(async () => printDoc(await fetchVoucherDoc()))} disabled={runV.busy}>{t("طباعة")}</button>
        </div>
        </div>
        {!validV && <Alert>تاريخ البداية يجب ألا يتجاوز تاريخ النهاية.</Alert>}
        <Alert>{list.error || action.error || runV.error}</Alert>

        <div className="table-wrap">
        {list.loading && !list.data ? (
          <Loading />
        ) : list.data && list.data.length > 0 ? (
          <table>
              <thead>
              <tr>
                <th>الرقم</th>
                <th>التاريخ</th>
                <th>النوع</th>
                <th>اسم الفرع</th>
                <th>الطرف</th>
                <th>البند</th>
                <th className="num">المبلغ</th>
                <th>الطريقة</th>
                <th>المرجع</th>
                <th>الحالة</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {list.data.map((p) => (
                <tr key={p.id} style={p.status === "voided" ? { opacity: 0.55 } : undefined}>
                  <td dir="ltr">{p.kind === "receipt" ? "RC" : "PY"}-{p.id}</td>
                  <td>{dateOnly(p.paid_on)}</td>
                  <td>{p.kind === "receipt" ? "قبض" : "دفع"}</td>
                  <td>{p.safe_branch_name ?? "—"}</td>
                  <td>{p.party_name ?? "—"}</td>
                  <td>{p.category_name ?? "—"}</td>
                  <td className="num">{money(p.amount)}</td>
                  <td>{methodLabel(p.method)}</td>
                  <td dir="ltr">{p.reference || "—"}</td>
                  <td>{p.status === "posted" ? <span className="badge badge-confirmed">مرحّل</span> : <span className="badge badge-cancelled">ملغى</span>}</td>
                  <td className="actions">
                    {isManager && p.status === "posted" && (
                      <button className="btn btn-sm btn-danger" onClick={() => voidIt(p)}>
                        إلغاء
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>لا توجد سندات في هذه الفترة.</Empty>
        )}
        <Pager list={list} />
        </div>
      </div>

      {/* تصنيفات البنك — إطار مستقل */}
      <div className="card" style={{ padding: 16, marginBottom: 16 }}>
        <h3 style={{ margin: "0 0 12px", fontSize: 16 }}>🗂️ تصنيفات البنك</h3>
        <div className="range-bar" style={{ marginBottom: 12, flexWrap: "wrap", gap: 10 }}>
        <label className="range-field">
          <span className="field-label">السند</span>
          <select value={docKindC} onChange={(e) => { setDocKindC(e.target.value as typeof docKindC); setStatusC(""); }}>
            <option value="">الكل</option>
            <option value="cheque-received">استلام شيك</option>
            <option value="cheque-issued">صرف شيك</option>
          </select>
        </label>
        <label className="range-field">
          <span className="field-label">نوع السند</span>
          <select value={statusC} onChange={(e) => setStatusC(e.target.value as ChequeStatus | "")} disabled={docKindC === ""}>
            {docKindC === "" ? (
              <option value="">—</option>
            ) : (
              <>
                <option value="">الكل</option>
                {((docKindC === "cheque-received" ? ["under_collection", "collected", "returned"] : ["issued", "cashed", "returned"]) as ChequeStatus[]).map((s) => (
                  <option key={s} value={s}>{chequeStatusLabel(s)}</option>
                ))}
              </>
            )}
          </select>
        </label>
        <label className="range-field">
          <span className="field-label">اسم الفرع</span>
          <select value={String(branchFilterC)} onChange={(e) => { setBranchFilterC(e.target.value === "" ? "" : Number(e.target.value)); setBankFilter(""); }}>
            <option value="">الكل</option>
            {(filterBranchesC.data ?? []).map((b) => (
              <option key={b.id} value={b.id}>{b.name}</option>
            ))}
          </select>
        </label>
        <label className="range-field">
          <span className="field-label">اسم البنك</span>
          <select value={String(bankFilter)} onChange={(e) => setBankFilter(e.target.value === "" ? "" : Number(e.target.value))}>
            <option value="">الكل</option>
            {(filterBanks.data ?? []).map((b) => (
              <option key={b.id} value={b.id}>{b.name}</option>
            ))}
          </select>
        </label>
        <label className="range-field">
          <span className="field-label">من تاريخ</span>
          <input type="date" value={fromC} max={toC || undefined} onChange={(e) => setFromC(e.target.value)} />
        </label>
        <label className="range-field">
          <span className="field-label">إلى تاريخ</span>
          <input type="date" value={toC} min={fromC || undefined} onChange={(e) => setToC(e.target.value)} />
        </label>
        </div>
        <div className="range-bar" style={{ marginBottom: 12, flexWrap: "wrap", gap: 10, alignItems: "flex-end" }}>
        <div style={{ display: "flex", gap: 6, marginInlineStart: "auto" }}>
          <button className="btn-view" onClick={() => void runC.run(async () => setPreviewDoc(await fetchChequeDoc()))} disabled={runC.busy}>{t("معاينة")}</button>
          <button className="btn-print pill-lg" onClick={() => void runC.run(async () => printDoc(await fetchChequeDoc()))} disabled={runC.busy}>{t("طباعة")}</button>
        </div>
        </div>
        <Alert>{runC.error}</Alert>
        <ChequesTable
          direction={docKindC === "cheque-received" ? "received" : docKindC === "cheque-issued" ? "issued" : ""}
          status={statusC}
          bankId={bankFilter}
          branchId={branchFilterC}
          dateFrom={fromC}
          dateTo={toC}
          onChanged={() => {}}
        />
      </div>
      {showReceiptDialog && (
        <PaymentDialog kind="customer" onClose={() => setShowReceiptDialog(false)} onSaved={() => { setShowReceiptDialog(false); list.reload(); }} />
      )}
      {showPaymentDialog && (
        <PaymentDialog kind="supplier" onClose={() => setShowPaymentDialog(false)} onSaved={() => { setShowPaymentDialog(false); list.reload(); }} />
      )}
      {chequeDialog && (
        <ChequeDialog direction={chequeDialog} onClose={() => setChequeDialog(null)} onSaved={() => { setChequeDialog(null); list.reload(); }} />
      )}
      {showPortfolio && (
        <PortfolioModal onClose={() => setShowPortfolio(false)} onChanged={() => list.reload()} />
      )}
      {showSafeBalance && (
        <SafeBalanceModal onClose={() => setShowSafeBalance(false)} />
      )}
      {txModal && (
        <AccountTransactionsModal kind={txModal} onClose={() => setTxModal(null)} />
      )}
      {previewDoc && (
        <DocPreviewModal doc={previewDoc} onClose={() => setPreviewDoc(null)} />
      )}
    </>
  );
}
