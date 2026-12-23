/** المحاسبة — تقارير المحاسبة والطباعة (مقسّم من Accounting.tsx). */
import { useState } from "react";
import { toast } from "../../toast";
import { api } from "../../api";
import { money } from "../../format";
import { escapeHtml } from "../../html";
import { useFetch } from "../../hooks";
import { Alert, Empty, Loading, Modal } from "../../ui";

// ============================================================ Reports tab
function printReport(title: string, bodyHtml: string) {
  const html = `<!doctype html><html dir="rtl" lang="ar"><head><meta charset="utf-8"><title>${escapeHtml(title)}</title>
  <style>
    body { font-family: "Segoe UI", Tahoma, Arial, sans-serif; padding: 24px; color: #1c2430; }
    h1 { font-size: 20px; margin-bottom: 4px; }
    .meta { color: #6b7686; font-size: 12px; margin-bottom: 16px; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { border: 1px solid #cbd5e1; padding: 6px 8px; }
    th { background: #f1f5f9; font-weight: 700; }
    .num { text-align: end; font-variant-numeric: tabular-nums; }
    .section { font-weight: 700; background: #e2e8f0; }
    .total { font-weight: 700; background: #f8fafc; }
    .grand { font-weight: 700; background: #dbeafe; }
    tfoot td { font-weight: 700; }
    @media print { body { padding: 12px; } }
  </style></head><body>
  <h1>${escapeHtml(title)}</h1>
  <div class="meta">MOZAD ERP — ${new Date().toLocaleString("ar-EG")}</div>
  ${bodyHtml}
  </body></html>`;
  const iframe = document.createElement("iframe");
  iframe.style.position = "fixed";
  iframe.style.right = "0";
  iframe.style.bottom = "0";
  iframe.style.width = "0";
  iframe.style.height = "0";
  iframe.style.border = "none";
  document.body.appendChild(iframe);
  const doc = iframe.contentDocument || iframe.contentWindow?.document;
  if (!doc) { document.body.removeChild(iframe); toast("تعذر الطباعة"); return; }
  doc.open();
  doc.write(html);
  doc.close();
  const win = iframe.contentWindow;
  if (win) {
    win.focus();
    setTimeout(() => { win.print(); }, 300);
  }
  setTimeout(() => { try { document.body.removeChild(iframe); } catch { /* الإطار رُبما أُزيل بالفعل */ } }, 60000);
}

/** صف حساب في التقارير المالية (ميزان المراجعة، قائمة الدخل، الميزانية). */
interface AccountRow {
  code?: string;
  name?: string;
  type?: string;
  amount?: number;
  balance?: number;
  [key: string]: string | number | null | undefined;
}

/** مجموعة في ميزان المراجعة التفصيلي (التجميع الشجري). */
interface TbGroup {
  code?: string;
  name?: string;
  opening?: number;
  debit?: number;
  credit?: number;
  closing?: number;
}

/** ميزان المراجعة التفصيلي. */
interface TbDetail {
  date_from?: string;
  date_to?: string;
  groups?: TbGroup[];
  rows: AccountRow[];
  totals: Record<string, number>;
}

/** إقرار ضريبة القيمة المضافة. */
interface VatReturn {
  input_vat: number;
  output_vat: number;
  net_payable: number;
}

/** تفصيل فواتير الإقرار: ناتج (مبيعات) ومدخلات (مشتريات). */
interface VatInvoices {
  output: AccountRow[];
  input: AccountRow[];
}

/** قائمة التدفقات النقدية. */
interface CashFlow {
  opening: number;
  closing: number;
  net_change: number;
  operating: AccountRow[];
  investing: AccountRow[];
  financing: AccountRow[];
  operating_total: number;
  investing_total: number;
  financing_total: number;
}

export function ReportsTab() {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [preview, setPreview] = useState<{ title: string; html: string } | null>(null);
  const [tbDetail, setTbDetail] = useState(false);
  const [vatInvoices, setVatInvoices] = useState(false);
  const qs = (p: string) => (from || to) ? `${p}${p.includes("?") ? "&" : "?"}${from ? `date_from=${from}` : ""}${from && to ? "&" : ""}${to ? `date_to=${to}` : ""}` : p;

  const tb = useFetch(() => api.get<any[]>(`/reports/financial/trial-balance${to ? `?as_of=${to}` : ""}`), `tb5-${to}`);
  const tbd = useFetch(() => (tbDetail ? api.get<TbDetail>(qs("/reports/financial/trial-balance/detail")) : Promise.resolve(null)), `tbd-${from}-${to}`);
  const vatInv = useFetch(() => (vatInvoices ? api.get<VatInvoices>(qs("/reports/financial/vat-return/invoices")) : Promise.resolve(null)), `vat-inv-${from}-${to}`);
  const pnlDetail = useFetch(() => api.get<any[]>(qs("/reports/financial/profit-loss-detail")), `pd-${from}-${to}`);
  const bs = useFetch(() => api.get<unknown>(`/reports/financial/balance-sheet${to ? `?as_of=${to}` : ""}`), `bs4-${to}`);
  const vat = useFetch(() => api.get<VatReturn>(qs("/reports/financial/vat-return")), `vat-${from}-${to}`);
  const cf = useFetch(() => api.get<CashFlow>(qs("/reports/financial/cash-flow")), `cf-${from}-${to}`);
  const byCC = useFetch(() => api.get<any[]>(qs("/reports/financial/profit-loss-by-cost-center")), `pnl-cc-${from}-${to}`);

  const trial = tb.data ?? [];
  const pnlRows = pnlDetail.data ?? [];

  const revenueRows = pnlRows.filter((r: AccountRow) => r.type === "revenue");
  const expenseRows = pnlRows.filter((r: AccountRow) => r.type === "expense");
  const assetRows = trial.filter((r: AccountRow) => r.type === "asset");
  const liabilityRows = trial.filter((r: AccountRow) => r.type === "liability");
  const equityRows = trial.filter((r: AccountRow) => r.type === "equity");

  const sumOf = (rows: AccountRow[], key = "balance") => rows.reduce((acc: number, r: AccountRow) => acc + (Number(r[key] ?? r.balance ?? r.amount) || 0), 0);
  const totalRevenue = revenueRows.reduce((s: number, r: AccountRow) => s + (Number(r.amount) || 0), 0);
  const totalExpenses = expenseRows.reduce((s: number, r: AccountRow) => s + (Number(r.amount) || 0), 0);
  const netProfit = totalRevenue - totalExpenses;
  const totalAssets = sumOf(assetRows);
  const totalLiabilities = sumOf(liabilityRows);
  const totalEquity = sumOf(equityRows);
  const totalBalance = trial.reduce((acc: number, r: AccountRow) => acc + (Number(r.balance) || 0), 0);

  return (
    <>
      <div className="range-bar" style={{ marginBottom: 16, display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <label>من تاريخ: <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
        <label>إلى تاريخ: <input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
        <button className="btn btn-sm" onClick={() => { setFrom(""); setTo(""); }}>إعادة تعيين</button>
        <button className="btn btn-sm btn-primary" onClick={() => { tb.reload(); pnlDetail.reload(); bs.reload(); cf.reload(); }}>تحديث</button>
      </div>

      <InventoryCheck key={to} day={to} />
      <div className="card card-pad" style={{ marginBottom: 20 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
          <h3 style={{ margin: 0 }}>🧾 إقرار ضريبة القيمة المضافة{from || to ? ` — ${from || "…"} إلى ${to || "…"}` : ""}</h3>
          <div style={{ display: "flex", gap: 6 }}>
            <button className={`btn btn-sm ${vatInvoices ? "btn-primary" : ""}`} onClick={() => setVatInvoices((v) => !v)} title="الناتج والمدخلات فاتورة فاتورة">📄 تفصيل الفواتير</button>
            <button className="btn btn-sm btn-primary" onClick={() => void api.download(qs("/reports/financial/vat-return/xlsx"), `vat-return-${from || "start"}_${to || "today"}.xlsx`)}>⬇️ Excel</button>
            <button className="btn btn-sm" onClick={() => { vat.reload(); }}>تحديث</button>
          </div>
        </div>
        <Alert>{vat.error}</Alert>
        {vat.loading ? <Loading /> : vat.data ? (
          <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
            {[
              ["ضريبة المخرجات (المبيعات)", vat.data.output_vat, "#15803d"],
              ["ضريبة المدخلات (المشتريات)", vat.data.input_vat, "#1f6feb"],
              ["الصافي المستحق للسداد", vat.data.net_payable, Number(vat.data.net_payable) >= 0 ? "#b91c1c" : "#15803d"],
            ].map(([label, value, color]) => (
              <div key={label as string} style={{ flex: "1 1 180px", border: "1px solid var(--border)", borderRadius: 10, padding: "10px 14px" }}>
                <div style={{ fontSize: 12, color: "var(--muted, #64748b)" }}>{label as string}</div>
                <div className="num" style={{ fontWeight: 800, fontSize: 18, color: color as string }}>{money(value as number)}</div>
              </div>
            ))}
          </div>
        ) : <Empty>لا توجد بيانات ضريبية للفترة</Empty>}
        {vatInvoices && (
          <div style={{ marginTop: 14 }}>
            <div style={{ display: "flex", gap: 6, marginBottom: 8 }}>
              <button className="btn btn-sm btn-primary" onClick={() => void api.download(qs("/reports/financial/vat-return/invoices/xlsx"), `vat-return-invoices_${from || "start"}_${to || "today"}.xlsx`)}>⬇️ Excel بالبنود</button>
              <button className="btn-print" title="طباعة PDF" onClick={() => void api.printPdf(qs("/reports/financial/vat-return/invoices/pdf"))}>PDF</button>
            </div>
            <Alert>{vatInv.error}</Alert>
            {vatInv.loading ? <Loading /> : vatInv.data ? (
              <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
                {([["الناتج — فواتير المبيعات", vatInv.data.output], ["المدخلات — فواتير المشتريات", vatInv.data.input]] as [string, AccountRow[]][]).map(([title, rows]) => (
                  <div key={title} style={{ flex: "1 1 320px" }}>
                    <h4 style={{ margin: "0 0 6px", fontSize: 13 }}>{title} ({rows.length})</h4>
                    {rows.length > 0 ? (
                      <div className="table-wrap" style={{ maxHeight: 320, overflow: "auto" }}>
                        <table style={{ width: "100%", fontSize: 13 }}>
                          <thead><tr><th>التاريخ</th><th>المستند</th><th>الطرف</th><th className="num">الصافي</th><th className="num">الضريبة</th><th className="num">الإجمالي</th></tr></thead>
                          <tbody>
                            {rows.map((row: AccountRow, i: number) => (
                              <tr key={i}>
                                <td>{row.date}</td>
                                <td dir="ltr">{row.doc}</td>
                                <td>{row.party ?? "—"}</td>
                                <td className="num">{row.net != null ? money(row.net) : "—"}</td>
                                <td className="num" style={{ fontWeight: 700 }}>{money(row.vat)}</td>
                                <td className="num">{row.total != null ? money(row.total) : "—"}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : <div className="muted" style={{ fontSize: 12 }}>— لا فواتير بالفترة</div>}
                  </div>
                ))}
              </div>
            ) : <Loading />}
          </div>
        )}
      </div>

      <div className="card card-pad" style={{ marginBottom: 20 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
          <h3 style={{ margin: 0 }}>💧 قائمة التدفقات النقدية{from || to ? ` — ${from || "…"} إلى ${to || "…"}` : ""}</h3>
          <div style={{ display: "flex", gap: 6 }}>
            <button className="btn btn-sm btn-primary" onClick={() => void api.download(qs("/reports/financial/cash-flow/xlsx"), `cash-flow-${from || "start"}_${to || "today"}.xlsx`)}>⬇️ Excel</button>
            <button className="btn btn-sm" onClick={() => { cf.reload(); }}>تحديث</button>
          </div>
        </div>
        <Alert>{cf.error}</Alert>
        {cf.loading ? <Loading /> : cf.data ? (
          <>
            <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginBottom: 12 }}>
              {[
                ["رصيد أول الفترة", cf.data.opening, "#64748b"],
                ["التشغيلي", cf.data.operating_total, Number(cf.data.operating_total) >= 0 ? "#15803d" : "#b91c1c"],
                ["الاستثماري", cf.data.investing_total, "#1f6feb"],
                ["التمويلي", cf.data.financing_total, "#7c3aed"],
                ["صافي التغير", cf.data.net_change, Number(cf.data.net_change) >= 0 ? "#15803d" : "#b91c1c"],
                ["رصيد آخر الفترة", cf.data.closing, "#0f172a"],
              ].map(([label, value, color]) => (
                <div key={label as string} style={{ flex: "1 1 150px", border: "1px solid var(--border)", borderRadius: 10, padding: "10px 14px" }}>
                  <div style={{ fontSize: 12, color: "var(--muted, #64748b)" }}>{label as string}</div>
                  <div className="num" style={{ fontWeight: 800, fontSize: 17, color: color as string }}>{money(value as number)}</div>
                </div>
              ))}
            </div>
            <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
              {([["التدفقات التشغيلية", cf.data.operating], ["التدفقات الاستثمارية", cf.data.investing], ["التدفقات التمويلية", cf.data.financing]] as [string, AccountRow[]][]).map(([title, rows]) => (
                <div key={title} style={{ flex: "1 1 260px" }}>
                  <h4 style={{ margin: "0 0 6px", fontSize: 13 }}>{title}</h4>
                  {rows.length > 0 ? (
                    <table style={{ width: "100%", fontSize: 13 }}>
                      <thead><tr><th>الحساب</th><th className="num">الأثر</th></tr></thead>
                      <tbody>
                        {rows.map((row: AccountRow) => (
                          <tr key={row.code}>
                            <td>{row.name} <span dir="ltr" style={{ color: "var(--muted, #64748b)", fontSize: 11 }}>({row.code})</span></td>
                            <td className="num" style={{ color: Number(row.amount) >= 0 ? "#15803d" : "#b91c1c" }}>{money(row.amount)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  ) : (
                    <div className="muted" style={{ fontSize: 12 }}>— لا حركة</div>
                  )}
                </div>
              ))}
            </div>
          </>
        ) : <Empty>لا حركة نقدية للفترة</Empty>}
      </div>

      <div className="card card-pad" style={{ marginBottom: 20 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
        <h3 style={{ margin: 0 }}>ميزان المراجعة (Trial Balance){tbDetail ? ` — ${tbd.data?.date_from ?? (from || "…")} إلى ${tbd.data?.date_to ?? (to || "…")}` : to ? ` — حتى ${to}` : ""}</h3>
        <div style={{ display: "flex", gap: 6 }}>
          <button className={`btn btn-sm ${tbDetail ? "btn-primary" : ""}`} onClick={() => setTbDetail((v) => !v)} title="افتتاحي + مدين/دائن الفترة + ختامي مع تجميع شجري">
            📑 تفصيلي
          </button>
          {tbDetail && (
            <>
              <button className="btn btn-sm btn-primary" onClick={() => void api.download(qs("/reports/financial/trial-balance/detail/xlsx"), `trial-balance-detail_${from || "start"}_${to || "today"}.xlsx`)}>⬇️ Excel</button>
              <button className="btn-print" title="طباعة PDF" onClick={() => void api.printPdf(qs("/reports/financial/trial-balance/detail/pdf"))}>PDF</button>
            </>
          )}
          {!tbDetail && (
            <>
              <button className="btn-print" title="طباعة PDF" onClick={() => void api.printPdf(`/reports/financial/trial-balance/pdf${to ? `?as_of=${to}` : ""}`)}>PDF</button>
              <button className="btn-view" onClick={() => {
                const rows = trial.map((r: AccountRow) => `<tr><td>${escapeHtml(r.code)}</td><td>${escapeHtml(r.name)}</td><td>${escapeHtml(r.type)}</td><td class="num">${money(r.balance)}</td></tr>`).join("");
                setPreview({ title: "ميزان المراجعة", html: `<table><thead><tr><th>الكود</th><th>الاسم</th><th>النوع</th><th class="num">الرصيد</th></tr></thead><tbody>${rows}</tbody><tfoot><tr><td colspan="3"><strong>المجموع</strong></td><td class="num"><strong>${money(totalBalance)}</strong></td></tr></tfoot></table>` });
              }}>معاينة</button>
            </>
          )}
        </div>
      </div>
      <Alert>{tb.error || tbd.error}</Alert>
      {tbDetail ? (
        tbd.loading ? <Loading /> : tbd.data ? (
          <>
            <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginBottom: 12 }}>
              {[
                ["افتتاحي (مدين/دائن)", `${money(tbd.data.totals.opening_debit)} / ${money(tbd.data.totals.opening_credit)}`],
                ["حركة الفترة (مدين/دائن)", `${money(tbd.data.totals.debit)} / ${money(tbd.data.totals.credit)}`],
                ["ختامي (مدين/دائن)", `${money(tbd.data.totals.closing_debit)} / ${money(tbd.data.totals.closing_credit)}`],
              ].map(([label, value]: string[]) => (
                <div key={label} style={{ flex: "1 1 200px", border: "1px solid var(--border)", borderRadius: 10, padding: "10px 14px" }}>
                  <div style={{ fontSize: 12, color: "var(--muted, #64748b)" }}>{label}</div>
                  <div className="num" style={{ fontWeight: 800, fontSize: 15 }}>{value}</div>
                </div>
              ))}
            </div>
            {(tbd.data.groups?.length ?? 0) > 0 && (
              <div className="table-wrap" style={{ marginBottom: 12 }}>
                <table>
                  <thead><tr><th colSpan={2} style={{ textAlign: "start" }}>🌲 التجميع الشجري (المجموعيات)</th><th className="num">افتتاحي</th><th className="num">مدين</th><th className="num">دائن</th><th className="num">ختامي</th></tr></thead>
                  <tbody>
                    {(tbd.data.groups ?? []).map((g: TbGroup, i: number) => (
                      <tr key={i} style={{ background: "#f8fafc" }}>
                        <td dir="ltr">{g.code}</td><td style={{ fontWeight: 700 }}>{g.name}</td>
                        <td className="num">{money(g.opening)}</td><td className="num">{money(g.debit)}</td>
                        <td className="num">{money(g.credit)}</td><td className="num" style={{ fontWeight: 700 }}>{money(g.closing)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <div className="table-wrap">
              <table>
                <thead><tr><th>الكود</th><th>الحساب</th><th className="num">افتتاحي</th><th className="num">مدين الفترة</th><th className="num">دائن الفترة</th><th className="num">ختامي</th></tr></thead>
                <tbody>
                  {tbd.data.rows.map((r: AccountRow, i: number) => (
                    <tr key={i}>
                      <td dir="ltr">{r.code}</td><td>{r.name}</td>
                      <td className="num">{money(r.opening)}</td><td className="num">{money(r.debit)}</td>
                      <td className="num">{money(r.credit)}</td><td className="num" style={{ fontWeight: 700 }}>{money(r.closing)}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr><td colSpan={2}><strong>الإجماليات (مدين/دائن حقيقيان)</strong></td>
                    <td className="num" style={{ fontSize: 11 }}>{money(tbd.data.totals.opening_debit)} / {money(tbd.data.totals.opening_credit)}</td>
                    <td className="num"><strong>{money(tbd.data.totals.debit)}</strong></td>
                    <td className="num"><strong>{money(tbd.data.totals.credit)}</strong></td>
                    <td className="num" style={{ fontSize: 11 }}>{money(tbd.data.totals.closing_debit)} / {money(tbd.data.totals.closing_credit)}</td>
                  </tr>
                </tfoot>
              </table>
            </div>
          </>
        ) : <Empty>لا توجد حسابات</Empty>
      ) : tb.loading ? <Loading /> : trial.length ? (
        <div className="table-wrap" style={{ marginBottom: 20 }}>
          <table>
            <thead><tr><th>الكود</th><th>الاسم</th><th>النوع</th><th className="num">الرصيد</th></tr></thead>
            <tbody>
              {trial.map((r: AccountRow, i: number) => (
                <tr key={i}><td dir="ltr">{r.code}</td><td>{r.name}</td><td>{r.type}</td><td className="num">{money(r.balance)}</td></tr>
              ))}
            </tbody>
            <tfoot>
              <tr><td colSpan={3}><strong>المجموع</strong></td><td className="num"><strong>{money(totalBalance)}</strong></td></tr>
            </tfoot>
          </table>
        </div>
      ) : <Empty>لا توجد حسابات</Empty>}
      </div>

      <div className="card card-pad" style={{ marginBottom: 20 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
        <h3 style={{ margin: 0 }}>قائمة الدخل (Profit & Loss){from || to ? ` — ${from || "…"} إلى ${to || "…"}` : ""}</h3>
        <div style={{ display: "flex", gap: 6 }}>
          <button className="btn-print" title="طباعة PDF" onClick={() => void api.printPdf(qs("/reports/financial/profit-loss/pdf"))}>PDF</button>
          <button className="btn-view" onClick={() => {
            const rev = revenueRows.map((r: AccountRow) => `<tr><td>${escapeHtml(r.code)}</td><td>${escapeHtml(r.name)}</td><td class="num">${money(r.amount)}</td></tr>`).join("");
            const exp = expenseRows.map((r: AccountRow) => `<tr><td>${escapeHtml(r.code)}</td><td>${escapeHtml(r.name)}</td><td class="num">${money(r.amount)}</td></tr>`).join("");
            const html = `<table><thead><tr><th>الكود</th><th>الحساب</th><th class="num">المبلغ</th></tr></thead><tbody>
              <tr class="section"><td colspan="3">الإيرادات (Revenue)</td></tr>${rev}
              <tr class="total"><td colspan="2">إجمالي الإيرادات</td><td class="num">${money(totalRevenue)}</td></tr>
              <tr class="section"><td colspan="3">المصاريف (Expenses)</td></tr>${exp}
              <tr class="total"><td colspan="2">إجمالي المصاريف</td><td class="num">${money(totalExpenses)}</td></tr>
            </tbody><tfoot><tr class="grand"><td colspan="2">صافي الربح / (الخسارة)</td><td class="num">${money(netProfit)}</td></tr></tfoot></table>`;
            setPreview({ title: "قائمة الدخل", html });
          }}>معاينة</button>
        </div>
      </div>
      <Alert>{pnlDetail.error}</Alert>
      {pnlDetail.loading ? <Loading /> : pnlRows.length ? (
        <div className="table-wrap" style={{ marginBottom: 20 }}>
          <table>
            <thead><tr><th>الكود</th><th>الحساب</th><th className="num">المبلغ</th></tr></thead>
            <tbody>
              <tr><td colSpan={3} style={{ fontWeight: 700, background: "var(--bg, #f1f5f9)" }}>الإيرادات (Revenue)</td></tr>
              {revenueRows.map((r: AccountRow, i: number) => (
                <tr key={`rev-${i}`}><td dir="ltr">{r.code}</td><td>{r.name}</td><td className="num">{money(r.amount)}</td></tr>
              ))}
              <tr style={{ fontWeight: 600 }}><td colSpan={2}>إجمالي الإيرادات</td><td className="num">{money(totalRevenue)}</td></tr>
              <tr><td colSpan={3} style={{ fontWeight: 700, background: "var(--bg, #f1f5f9)" }}>المصاريف (Expenses)</td></tr>
              {expenseRows.map((r: AccountRow, i: number) => (
                <tr key={`exp-${i}`}><td dir="ltr">{r.code}</td><td>{r.name}</td><td className="num">{money(r.amount)}</td></tr>
              ))}
              <tr style={{ fontWeight: 600 }}><td colSpan={2}>إجمالي المصاريف</td><td className="num">{money(totalExpenses)}</td></tr>
            </tbody>
            <tfoot>
              <tr style={{ fontWeight: 700 }}><td colSpan={2}>صافي الربح / (الخسارة)</td><td className="num">{money(netProfit)}</td></tr>
            </tfoot>
          </table>
        </div>
      ) : <Empty>لا حركات في هذه الفترة — سجّل دفعة/استلم PO/أكّد SO لتوليد قيود</Empty>}
      </div>

      <div className="card card-pad" style={{ marginBottom: 20 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
          <h3 style={{ margin: 0 }}>🏢 قائمة الدخل حسب مركز التكلفة{from || to ? ` — ${from || "…"} إلى ${to || "…"}` : ""}</h3>
        </div>
        <Alert>{byCC.error}</Alert>
        {byCC.loading ? <Loading /> : (byCC.data ?? []).length ? (
          <div className="table-wrap">
            <table>
              <thead><tr><th>مركز التكلفة</th><th className="num">الإيرادات</th><th className="num">المصاريف</th><th className="num">الصافي</th></tr></thead>
              <tbody>
                {(byCC.data ?? []).map((r: AccountRow) => (
                  <tr key={r.cost_center_id ?? "none"}>
                    <td>{r.name}</td>
                    <td className="num">{money(r.revenue)}</td>
                    <td className="num">{money(r.expenses)}</td>
                    <td className="num" style={{ fontWeight: 700, color: Number(r.net_profit) >= 0 ? "#15803d" : "#b91c1c" }}>{money(r.net_profit)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <Empty>لا بنود إيراد/مصروف في الفترة</Empty>}
      </div>

      <div className="card card-pad" style={{ marginBottom: 20 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
        <h3 style={{ margin: 0 }}>الميزانية (Balance Sheet){to ? ` — حتى ${to}` : ""}</h3>
        <div style={{ display: "flex", gap: 6 }}>
          <button className="btn-print" title="طباعة PDF" onClick={() => void api.printPdf(`/reports/financial/balance-sheet/pdf${to ? `?as_of=${to}` : ""}`)}>PDF</button>
          <button className="btn-view" onClick={() => {
            const ast = assetRows.map((r: AccountRow) => `<tr><td>${escapeHtml(r.code)}</td><td>${escapeHtml(r.name)}</td><td class="num">${money(r.balance)}</td></tr>`).join("");
            const liab = liabilityRows.map((r: AccountRow) => `<tr><td>${escapeHtml(r.code)}</td><td>${escapeHtml(r.name)}</td><td class="num">${money(r.balance)}</td></tr>`).join("");
            const eq = equityRows.map((r: AccountRow) => `<tr><td>${escapeHtml(r.code)}</td><td>${escapeHtml(r.name)}</td><td class="num">${money(r.balance)}</td></tr>`).join("");
            const html = `<table><thead><tr><th>الكود</th><th>الحساب</th><th class="num">المبلغ</th></tr></thead><tbody>
              <tr class="section"><td colspan="3">الأصول (Assets)</td></tr>${ast}
              <tr class="total"><td colspan="2">إجمالي الأصول</td><td class="num">${money(totalAssets)}</td></tr>
              <tr class="section"><td colspan="3">الخصوم (Liabilities)</td></tr>${liab}
              <tr class="total"><td colspan="2">إجمالي الخصوم</td><td class="num">${money(totalLiabilities)}</td></tr>
              <tr class="section"><td colspan="3">حقوق الملكية (Equity)</td></tr>${eq}
              <tr class="total"><td colspan="2">إجمالي حقوق الملكية</td><td class="num">${money(totalEquity)}</td></tr>
            </tbody><tfoot>
              <tr class="grand"><td colspan="2">الخصوم + حقوق الملكية</td><td class="num">${money(totalLiabilities + totalEquity)}</td></tr>
              <tr class="grand"><td colspan="2">متوازنة؟ (Assets = Liab + Equity)</td><td class="num">${totalAssets === totalLiabilities + totalEquity ? "نعم ✓" : "لا ✗"}</td></tr>
            </tfoot></table>`;
            setPreview({ title: "الميزانية", html });
          }}>معاينة</button>
        </div>
      </div>
      <Alert>{bs.error}</Alert>
      {bs.loading ? <Loading /> : bs.data ? (
        <div className="table-wrap" style={{ marginBottom: 20 }}>
          <table>
            <thead><tr><th>الكود</th><th>الحساب</th><th className="num">المبلغ</th></tr></thead>
            <tbody>
              <tr><td colSpan={3} style={{ fontWeight: 700, background: "var(--bg, #f1f5f9)" }}>الأصول (Assets)</td></tr>
              {assetRows.map((r: AccountRow, i: number) => (
                <tr key={`ast-${i}`}><td dir="ltr">{r.code}</td><td>{r.name}</td><td className="num">{money(r.balance)}</td></tr>
              ))}
              <tr style={{ fontWeight: 600 }}><td colSpan={2}>إجمالي الأصول</td><td className="num">{money(totalAssets)}</td></tr>
              <tr><td colSpan={3} style={{ fontWeight: 700, background: "var(--bg, #f1f5f9)" }}>الخصوم (Liabilities)</td></tr>
              {liabilityRows.map((r: AccountRow, i: number) => (
                <tr key={`liab-${i}`}><td dir="ltr">{r.code}</td><td>{r.name}</td><td className="num">{money(r.balance)}</td></tr>
              ))}
              <tr style={{ fontWeight: 600 }}><td colSpan={2}>إجمالي الخصوم</td><td className="num">{money(totalLiabilities)}</td></tr>
              <tr><td colSpan={3} style={{ fontWeight: 700, background: "var(--bg, #f1f5f9)" }}>حقوق الملكية (Equity)</td></tr>
              {equityRows.map((r: AccountRow, i: number) => (
                <tr key={`eq-${i}`}><td dir="ltr">{r.code}</td><td>{r.name}</td><td className="num">{money(r.balance)}</td></tr>
              ))}
              <tr style={{ fontWeight: 600 }}><td colSpan={2}>إجمالي حقوق الملكية</td><td className="num">{money(totalEquity)}</td></tr>
            </tbody>
            <tfoot>
              <tr style={{ fontWeight: 700 }}><td colSpan={2}>الخصوم + حقوق الملكية</td><td className="num">{money(totalLiabilities + totalEquity)}</td></tr>
              <tr style={{ fontWeight: 700, color: totalAssets === totalLiabilities + totalEquity ? "var(--ok, #1a7f4b)" : "var(--danger, #c93c37)" }}>
                <td colSpan={2}>متوازنة؟ (Assets = Liab + Equity)</td>
                <td className="num">{totalAssets === totalLiabilities + totalEquity ? "نعم ✓" : "لا ✗"}</td>
              </tr>
            </tfoot>
          </table>
        </div>
      ) : <Empty>لا بيانات</Empty>}
      </div>
    {preview && (
      <Modal title={preview.title} onClose={() => setPreview(null)} wide>
        <div dangerouslySetInnerHTML={{ __html: preview.html }} />
        <div className="form-actions" style={{ marginTop: 12 }}>
          <button className="btn btn-primary" onClick={() => printReport(preview.title, preview.html)}>طباعة</button>
          <button type="button" className="btn" onClick={() => setPreview(null)}>إغلاق</button>
        </div>
      </Modal>
    )}
    </>
  );
}

type InventoryTotals = {
  as_of: string;
  computed_value: number;
  ledger_total: number;
  difference: number;
};

function InventoryCheck({ day }: { day: string }) {
  const [result, setResult] = useState<InventoryTotals | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const path = "/reports/financial/inventory-reconcile";
  async function check(excel: boolean) {
    setBusy(true);
    setError("");
    try {
      if (excel && result) {
        await api.download(path + "/xlsx?as_of=" + result.as_of, "inventory-" + result.as_of + ".xlsx");
      } else {
        setResult(null);
        setResult(await api.get<InventoryTotals>(path + (day ? "?as_of=" + day : "")));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذرت مطابقة المخزون");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card card-pad" style={{ marginBottom: 20 }}>
      <h3>مطابقة المخزون مع الدفاتر</h3>
      <p>تاريخ التقييم حسب نهاية الفترة المحددة أعلاه، ويشمل رصيد تحت التشغيل والبضاعة في الطريق.</p>
      <button className="btn btn-sm btn-primary" disabled={busy} onClick={() => void check(false)}>
        {busy ? "جارٍ التحميل…" : "مطابقة المخزون"}
      </button>
      {error && <p role="alert">{error}</p>}
      {result && <div aria-live="polite">
        <p>التاريخ {result.as_of} · قيمة المخزون {money(result.computed_value)} · إجمالي الدفاتر {money(result.ledger_total)}</p>
        <strong>الفرق {money(result.difference)}</strong>{" "}
        <button className="btn btn-sm" disabled={busy} onClick={() => void check(true)}>تصدير المطابقة Excel</button>
      </div>}
    </section>
  );
}
