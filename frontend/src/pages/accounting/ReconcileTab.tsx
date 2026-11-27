/** المحاسبة — مطابقة الأرصدة المخزنة مع الدفتر (مقسّم من Accounting.tsx). */
import { useState } from "react";
import { api } from "../../api";
import { useAuth } from "../../auth";
import { money } from "../../format";
import { useAction, useFetch } from "../../hooks";
import type { ChartAccount, ReconcileOut } from "../../types";
import { Alert, Field, Loading, Modal } from "../../ui";

export function ReconcileTab() {
  const { isManager } = useAuth();
  const report = useFetch(() => api.get<ReconcileOut>("/chart-of-accounts/reconcile"), "reconcile");
  const accounts = useFetch(() => api.get<ChartAccount[]>("/chart-of-accounts"), "reconcile-coa");
  const act = useAction();
  const [applied, setApplied] = useState<string | null>(null);
  const [selectionOverride, setSelectionOverride] = useState<{ report: ReconcileOut | null; selected: Set<number> } | null>(null);
  const selected = selectionOverride?.report === report.data
    ? selectionOverride.selected
    : new Set((report.data?.lines ?? []).filter((l) => Number(l.drift) !== 0).map((l) => l.account_id));
  const [journalOpen, setJournalOpen] = useState(false);
  const [counterId, setCounterId] = useState<string>("");

  const driftedIds = report.data ? report.data.lines.filter((l) => Number(l.drift) !== 0).map((l) => l.account_id) : [];
  const allDriftedSelected = driftedIds.length > 0 && driftedIds.every((id) => selected.has(id));

  const toggle = (id: number, checked: boolean) => {
    setSelectionOverride((prev) => {
      const current = prev?.report === report.data
        ? prev.selected
        : new Set((report.data?.lines ?? []).filter((l) => Number(l.drift) !== 0).map((l) => l.account_id));
      const next = new Set(current);
      if (checked) next.add(id);
      else next.delete(id);
      return { report: report.data, selected: next };
    });
  };

  const toggleAllDrifted = (checked: boolean) => {
    setSelectionOverride({ report: report.data, selected: checked ? new Set(driftedIds) : new Set() });
  };

  const applyRebuild = () => {
    const ids = [...selected];
    if (!ids.length) return;
    if (!window.confirm(`إعادة بناء الرصيد المخزن لـ ${ids.length} حساب من دفتر الأستاذ؟ الأرصدة الافتتاحية غير المرحلة بقيود ستُمتص.`)) return;
    void act.run(async () => {
      const res = await api.post<ReconcileOut>("/chart-of-accounts/reconcile/apply", { account_ids: ids, mode: "rebuild" });
      setApplied(`تمت إعادة البناء — الحسابات المعدلة: ${res.changed}`);
      report.reload();
    });
  };

  const applyJournal = () => {
    const ids = [...selected];
    if (!ids.length || !counterId) return;
    const counter = counterAccount();
    if (!window.confirm(`ترحيل فروق ${ids.length} حساب كقيد محاسبي موزون على «${counter?.name ?? ""}»؟`)) return;
    void act.run(async () => {
      const res = await api.post<ReconcileOut>("/chart-of-accounts/reconcile/apply", { account_ids: ids, mode: "journal", counter_account_id: Number(counterId) });
      setApplied(`تم الترحيل — الحسابات المعدلة: ${res.changed}${res.journal_entry_id ? ` · قيد رقم ${res.journal_entry_id}` : ""}`);
      setJournalOpen(false);
      report.reload();
    });
  };

  const syncCash = () => {
    if (!window.confirm("مزامنة أرصدة الخزائن والبنوك مع حساباتها المرتبطة في الشجرة؟")) return;
    void act.run(async () => {
      const res = await api.post<{ synced: number }>("/chart-of-accounts/reconcile/sync-cash", {});
      setApplied(`تمت المزامنة — الخزائن/البنوك المحدّثة: ${res.synced}`);
      report.reload();
    });
  };

  const counterCandidates = (accounts.data ?? []).filter((a) => !a.is_group && a.is_active);
  const counterAccount = () => counterCandidates.find((a) => a.id === Number(counterId));

  const driftBadge = (d: string) => {
    const v = Number(d);
    if (v === 0) return <span className="badge badge-confirmed">مطابق</span>;
    return <span className="badge badge-cancelled">{money(d)}</span>;
  };

  return (
    <>
      <div dir="rtl" style={{ marginBottom: 10, padding: "8px 12px", borderRadius: 8, fontSize: 13, background: "#fff4d6", color: "#9a6700" }}>
        ℹ️ المطابقة تقارن الرصيد المخزن لكل حساب بصافي بنود دفتر الأستاذ. أي فرق يعني رصيدًا افتتاحيًا زُرع دون قيد أو انحرافًا. اختر الحسابات ثم: «إعادة البناء» تمتص الفرق من الدفتر، أو «ترحيل كقيود» يُثبت الفرق بقيد موزون على حساب مقابل (مثل رأس المال للأرصدة الافتتاحية).
      </div>
      <Alert>{report.error || act.error}</Alert>
      {applied && (
        <div dir="rtl" style={{ marginBottom: 10, padding: "8px 12px", borderRadius: 8, fontSize: 13, background: "var(--ok-bg, #e8f5e9)", color: "var(--ok-fg, #1b5e20)" }}>
          ✓ {applied}
        </div>
      )}
      {report.loading && !report.data ? (
        <Loading />
      ) : report.data ? (
        <>
          {isManager && (
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
              <button className="btn" disabled={act.busy || selected.size === 0} onClick={applyRebuild} title="يكتب الرصيد المخزن من دفتر الأستاذ للحسابات المختارة">
                {act.busy ? "جارٍ التنفيذ…" : `🔧 إعادة البناء من الدفتر (${selected.size})`}
              </button>
              <button className="btn" disabled={act.busy || selected.size === 0} onClick={() => setJournalOpen(true)} title="يرحّل الفرق كقيد محاسبي موزون على حساب مقابل">
                📝 ترحيل الفرق كقيود
              </button>
              <button className="btn btn-secondary" disabled={act.busy} onClick={syncCash} title="يزامن رصيد كل خزينة/بنك مع حسابه المرتبط">
                🔄 مزامنة الخزائن والبنوك
              </button>
            </div>
          )}
          <div className="card table-wrap">
            <table>
              <thead>
                <tr>
                  {isManager && (
                    <th style={{ width: 36 }}>
                      <input type="checkbox" checked={allDriftedSelected} onChange={(e) => toggleAllDrifted(e.target.checked)} title="تحديد كل الحسابات المتنافرة" />
                    </th>
                  )}
                  <th>الكود</th><th>الحساب</th><th>النوع</th><th className="num">الرصيد المخزن</th><th className="num">رصيد الدفتر</th><th className="num">الفرق</th>
                </tr>
              </thead>
              <tbody>
                {report.data.lines.map((l) => {
                  const drifted = Number(l.drift) !== 0;
                  return (
                    <tr key={l.account_id} style={drifted ? { background: "#fff8e1" } : undefined}>
                      {isManager && (
                        <td>
                          <input type="checkbox" checked={selected.has(l.account_id)} disabled={!drifted} onChange={(e) => toggle(l.account_id, e.target.checked)} />
                        </td>
                      )}
                      <td dir="ltr">{l.code}</td>
                      <td>{l.name}</td>
                      <td>{l.type === "asset" ? "أصل" : l.type === "liability" ? "التزام" : l.type === "revenue" ? "إيراد" : l.type === "expense" ? "مصروف" : "حقوق ملكية"}</td>
                      <td className="num">{money(l.stored)}</td>
                      <td className="num">{money(l.ledger)}</td>
                      <td className="num">{driftBadge(String(l.drift))}</td>
                    </tr>
                  );
                })}
              </tbody>
              <tfoot>
                <tr>
                  {isManager && <td />}
                  <td colSpan={3}><strong>الإجمالي</strong></td>
                  <td className="num"><strong>{money(report.data.total_stored)}</strong></td>
                  <td className="num"><strong>{money(report.data.total_ledger)}</strong></td>
                  <td className="num"><strong>{money(report.data.total_drift)}</strong></td>
                </tr>
              </tfoot>
            </table>
          </div>
        </>
      ) : (
        <Loading />
      )}
      {journalOpen && (
        <Modal title="ترحيل الفروق كقيد محاسبي" onClose={() => setJournalOpen(false)}>
          <div dir="rtl" style={{ marginBottom: 10, padding: "8px 12px", borderRadius: 8, fontSize: 13, background: "#fff4d6", color: "#9a6700" }}>
            ℹ️ سيُنشأ قيد واحد موزون: سطر لكل حساب مختار بصافي فرقه، وسطر مقابل على الحساب المختار أدناه (للأرصدة الافتتاحية استخدم «رأس المال» 3100).
          </div>
          <Field label="الحساب المقابل">
            <select value={counterId} onChange={(e) => setCounterId(e.target.value)}>
              <option value="">— اختر —</option>
              {counterCandidates.map((a) => (
                <option key={a.id} value={a.id}>{a.code} — {a.name}</option>
              ))}
            </select>
          </Field>
          <div className="form-actions">
            <button className="btn" onClick={() => setJournalOpen(false)}>إلغاء</button>
            <button className="btn btn-primary" disabled={act.busy || !counterId || selected.size === 0} onClick={applyJournal}>
              {act.busy ? "جارٍ الترحيل…" : `ترحيل ${selected.size} حساب`}
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
