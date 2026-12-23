/** المحاسبة — مطابقة كشف البنك (مقسّم من Accounting.tsx). */
import { useState, useRef } from "react";
import { toast } from "../../toast";
import { api } from "../../api";
import { money, num } from "../../format";
import { useFetch } from "../../hooks";
import { ImportProgress, useImportProgress } from "../../importProgress";
import type { BankRecSummary, BankStatementLine } from "../../types";
import { Alert, Empty, Modal } from "../../ui";

// ============================================================ Bank reconciliation tab
/** رد استيراد كشف البنك (معاينة أو تطبيق) — sample + errors + مِعَدّاد المكرر من الفحص المسبق. */
interface BankImportReply {
  preview: boolean;
  rows: number;
  will_create?: number;
  created: number;
  updated: number;
  duplicates: number;
  errors: string[];
  duplicate_notes?: string[];
  sample?: { row: number; date: string; description: string; amount: number; result: string }[];
}

export function BankRecTab() {
  const banks = useFetch(() => api.get<{ id: number; name: string; balance: number }[]>("/banks"), "banks-rec");
  const [bankId, setBankId] = useState<string>("");
  const lines = useFetch(
    () => (bankId ? api.get<BankStatementLine[]>(`/banks/${bankId}/statements`) : Promise.resolve(null)),
    `bank-lines-${bankId}`,
  );
  const summary = useFetch(
    () => (bankId ? api.get<BankRecSummary>(`/banks/${bankId}/statements/summary`) : Promise.resolve(null)),
    `bank-summary-${bankId}`,
  );
  const importRef = useRef<HTMLInputElement | null>(null);
  const prog = useImportProgress();
  const [busy, setBusy] = useState(false);
  const [importing, setImporting] = useState(false);
  const [pending, setPending] = useState<{ file: File; reply: BankImportReply } | null>(null);

  // فحص الملف أولًا (معاينة بلا تسجيل) — المكرر/المتداخل يُكشف هنا قبل أي كتابة
  const checkFile = async (file: File) => {
    if (!bankId) { toast("اختر البنك أولًا"); return; }
    setBusy(true);
    try {
      const res = await prog.runJob<BankImportReply>({
        path: `/banks/${bankId}/statements/import/jobs`,
        fields: { preview: true },
        file,
        poll: (id) => `/banks/${bankId}/statements/import/jobs/${id}`,
      });
      prog.reset();
      if (res) setPending({ file, reply: res });
    } catch (e) { prog.reset(); toast((e as Error).message, "error"); }
    finally { setBusy(false); }
  };

  const confirmImport = async () => {
    if (!pending || !bankId) return;
    setImporting(true);
    try {
      const res = await prog.runJob<BankImportReply>({
        path: `/banks/${bankId}/statements/import/jobs`,
        fields: { preview: false },
        file: pending.file,
        poll: (id) => `/banks/${bankId}/statements/import/jobs/${id}`,
        rowsHint: pending.reply.rows,
      });
      prog.reset();
      if (!res) return;
      toast(
        `اكتمل استيراد الكشف: ${num(res.created)} سطر` +
        (res.duplicates ? ` · تخطي ${num(res.duplicates)} مكرر/متداخل` : "") +
        (res.errors.length ? ` · ${num(res.errors.length)} خطأ` : ""),
      );
      setPending(null);
      lines.reload();
      summary.reload();
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setImporting(false); }
  };
  const match = async (l: BankStatementLine) => {
    const pid = prompt("رقم السند المطلوب مطابقته (payment id):", l.matched_payment_id ? String(l.matched_payment_id) : "");
    if (pid === null) return;
    try {
      await api.post(`/banks/${bankId}/statements/${l.id}/match`, { payment_id: pid ? Number(pid) : null });
      lines.reload();
      summary.reload();
    } catch (e) { toast((e as Error).message, "error"); }
  };
  const rows = (lines.data as BankStatementLine[] | null) ?? [];
  const sm = summary.data as BankRecSummary | null;
  return (
    <>
      <div className="page-actions" style={{ marginBottom: 12, gap: 8 }}>
        <select value={bankId} onChange={(e) => { setBankId(e.target.value); }} style={{ minWidth: 200 }}>
          <option value="">— اختر البنك —</option>
          {(banks.data ?? []).map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
        <input ref={importRef} type="file" accept=".csv,.xlsx,text/csv" style={{ display: "none" }}
          onChange={(e) => { const f = e.target.files?.[0]; if (f) void checkFile(f); e.target.value = ""; }} />
        <button className="btn btn-primary" disabled={!bankId || busy} onClick={() => importRef.current?.click()}>
          {busy ? "… جارٍ الفحص" : "⬆️ استيراد كشف (CSV/Excel)"}
        </button>
        <button className="btn" disabled={!bankId || busy} onClick={async () => {
          try {
            const r: any = await api.post(`/banks/${bankId}/statements/auto-match`, {});
            toast(`مطابق آليًا: ${r?.matched ?? 0} · غامض: ${r?.ambiguous ?? 0} · بلا مرشح: ${r?.unmatched_left ?? 0}`);
            lines.reload();
            summary.reload();
          } catch (e) { toast((e as Error).message, "error"); }
        }}>⚡ مطابقة آلية</button>
      </div>
      {sm && (
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginBottom: 12 }}>
          {[
            ["صافي الكشف", money(sm.statement_balance)],
            ["رصيد الدفاتر", money(sm.ledger_balance)],
            ["المطابق", money(sm.matched_total)],
            ["غير مطابق", String(sm.unmatched_count)],
            ["الفرق", money(sm.difference)],
          ].map(([k, v]) => (
            <div key={k} style={{ border: "1px solid var(--border)", borderRadius: 10, padding: "8px 14px" }}>
              <div style={{ fontSize: 12, color: "var(--muted, #64748b)" }}>{k}</div>
              <div className="num" style={{ fontWeight: 700 }}>{v}</div>
            </div>
          ))}
        </div>
      )}
      <Alert>{lines.error}</Alert>
      <ImportProgress state={prog.state} onCancel={prog.cancel} />
      {pending && (
        <Modal title="مراجعة كشف البنك قبل الرفع" onClose={() => setPending(null)}>
          <p style={{ marginTop: 0, color: "var(--muted, #6B778A)", fontSize: 13 }}>
            الملف: <b dir="ltr">{pending.file.name}</b> — فحص بدون تسجيل، الرفع الفعلي يتم بعد تأكيدك.
          </p>
          <div style={{ display: "flex", gap: 10, margin: "14px 0" }}>
            <div style={{ flex: 1, padding: 12, borderRadius: 10, background: "#e8f5e9", color: "#1b5e20", textAlign: "center" }}>
              <div style={{ fontSize: 26, fontWeight: 700 }}>{num(pending.reply.will_create ?? pending.reply.created)}</div>
              <div style={{ fontSize: 12 }}>سطر سليم سيُضاف</div>
            </div>
            <div style={{ flex: 1, padding: 12, borderRadius: 10, background: (pending.reply.duplicates ?? 0) > 0 ? "#fff8f1" : "#efeef4", color: (pending.reply.duplicates ?? 0) > 0 ? "#8a5a00" : "#555", textAlign: "center" }}>
              <div style={{ fontSize: 26, fontWeight: 700 }}>{num(pending.reply.duplicates ?? 0)}</div>
              <div style={{ fontSize: 12 }}>مكرر/متداخل سيُتخطى</div>
            </div>
            <div style={{ flex: 1, padding: 12, borderRadius: 10, background: pending.reply.errors.length ? "#fdecea" : "#efeef4", color: pending.reply.errors.length ? "#93321b" : "#555", textAlign: "center" }}>
              <div style={{ fontSize: 26, fontWeight: 700 }}>{num(pending.reply.errors.length)}</div>
              <div style={{ fontSize: 12 }}>خطأ</div>
            </div>
          </div>
          {pending.reply.sample?.length ? (
            <div className="table-wrap" style={{ maxHeight: 180, overflowY: "auto", border: "1px solid var(--border, #e2e8f0)", borderRadius: 8, marginBottom: 12 }}>
              <table style={{ fontSize: 12.5 }}>
                <thead><tr><th>السطر</th><th>التاريخ</th><th>الوصف</th><th className="num">المبلغ</th><th>النتيجة</th></tr></thead>
                <tbody>
                  {pending.reply.sample.map((r, i) => (
                    <tr key={i}>
                      <td dir="ltr">{r.row}</td>
                      <td dir="ltr">{r.date}</td>
                      <td>{r.description}</td>
                      <td className="num">{money(r.amount)}</td>
                      <td>{r.result}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
          {(pending.reply.errors.length > 0 || (pending.reply.duplicate_notes ?? []).length > 0) && (
            <ul dir="rtl" style={{ maxHeight: 140, overflowY: "auto", margin: "0 0 14px", paddingRight: 18, fontSize: 13, color: "#93321b" }}>
              {(pending.reply.duplicate_notes ?? []).slice(0, 10).map((err, i) => <li key={`d${i}`}>⚠️ {err}</li>)}
              {pending.reply.errors.slice(0, 10).map((err, i) => <li key={i}>{err}</li>)}
              {pending.reply.errors.length + (pending.reply.duplicate_notes ?? []).length > 10 && (
                <li>… ({num(pending.reply.errors.length + (pending.reply.duplicate_notes ?? []).length - 10)} أخرى)</li>
              )}
            </ul>
          )}
          <div style={{ display: "flex", gap: 8 }}>
            <button className="btn btn-primary" disabled={importing || !(pending.reply.will_create ?? pending.reply.created)} onClick={() => void confirmImport()} style={{ flex: 1 }}>
              {importing ? "… جارٍ الرفع" : `تأكيد الرفع (${num(pending.reply.will_create ?? pending.reply.created)} سطر)`}
            </button>
            <button className="btn" disabled={importing} onClick={() => setPending(null)}>إلغاء</button>
          </div>
        </Modal>
      )}
      {!bankId ? <Empty>اختر بنكًا لعرض كشفه المستورد</Empty> : rows.length ? (
        <div className="table-wrap">
          <table>
            <thead><tr><th>التاريخ</th><th>الوصف</th><th>المبلغ</th><th>السند المطابق</th><th></th></tr></thead>
            <tbody>
              {rows.map((l) => (
                <tr key={l.id} style={!l.posted_in_entry_id && !l.matched_payment_id ? { background: "rgba(245,158,11,.06)" } : undefined}>
                  <td dir="ltr">{l.value_date}</td>
                  <td>{l.description}</td>
                  <td className="num">{money(l.amount)}</td>
                  <td>{l.posted_in_entry_id ? `قيد تسوية #${l.posted_in_entry_id}` : l.matched_payment_id ? `#${l.matched_payment_id}${l.matched_payment_reference ? ` · ${l.matched_payment_reference}` : ""}` : "—"}</td>
                  <td>{!l.posted_in_entry_id && <button className="btn btn-sm" onClick={() => match(l)}>{l.matched_payment_id ? "فك/تعديل" : "مطابقة"}</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Empty>لا سطور مستوردة — استورد كشف بنك CSV/Excel (date · description · amount)</Empty>}
    </>
  );
}
