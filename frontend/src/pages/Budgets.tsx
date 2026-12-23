/** الموازنات: موازنة سنوية (حساب × شهر) مقابل الفعلي من القيود المُرحّلة. */
import { useState } from "react";
import { api } from "../api";
import { money, num } from "../format";
import { useAction, useFetch } from "../hooks";
import { useI18n } from "../i18n";
import { Alert, Empty, Loading, PageHeader } from "../ui";

interface BudgetSummary { id: number; year: number; name: string; lines_count: number; total_budget: number; created_at: string | null }
interface BudgetLine { account_id: number; account_code: string; account_name: string; account_type: string; month: number; amount: number }
interface BudgetDetail { id: number; year: number; name: string; lines: BudgetLine[] }
interface Account { id: number; code: string; name: string; type: string; is_group?: boolean }
interface MonthCell { month: number; budget: number; actual: number; variance: number }
interface ReportRow { account_id: number; code: string; name: string; type: string; months: (MonthCell | null)[]; total_budget: number; total_actual: number; total_variance: number }
interface BudgetReport { id: number; year: number; name: string; accounts: ReportRow[]; total_budget: number; total_actual: number; total_variance: number }

const MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"];

function Variance({ v }: { v: number }) {
  const good = v >= 0;
  return (
    <span style={{ color: good ? "var(--ok, #15803d)" : "var(--danger, #b91c1c)", fontWeight: 600 }}>
      {good ? "▲" : "▼"} {money(Math.abs(v))}
    </span>
  );
}

function ReportView({ rep }: { rep: BudgetReport }) {
  const { t } = useI18n();
  const [exceptions, setExceptions] = useState(false);
  const adverse = rep.accounts.filter(a => Number(a.total_variance) < 0)
    .sort((a,b) => Number(a.total_variance) - Number(b.total_variance));
  return (
    <>
      <div className="grid kpis" style={{ gridTemplateColumns: "repeat(auto-fit,minmax(200px,1fr))", gap: 12, margin: "12px 0" }}>
        <div className="card kpi"><div className="label">{t("إجمالي الموازنة")}</div><div className="value">{money(rep.total_budget)}</div></div>
        <div className="card kpi"><div className="label">{t("إجمالي الفعلي")}</div><div className="value">{money(rep.total_actual)}</div></div>
        <div className="card kpi"><div className="label">{t("الانحراف")}</div>
          <div className="value"><Variance v={rep.total_variance} /></div></div>
      </div>
      <label><input type="checkbox" checked={exceptions} onChange={e => setExceptions(e.target.checked)} />
        عرض الحسابات ذات الانحراف السلبي فقط، الأكبر أولًا ({adverse.length})</label>
      {exceptions && <p>إجمالي الانحرافات السلبية {money(adverse.reduce((n,a) => n - Number(a.total_variance), 0))} · مؤشرات الأعلى لكل الحسابات</p>}
      <div className="card card-pad">
        <h3>{t("الموازنة مقابل الفعلي")} — {rep.year}</h3>
        {rep.accounts.length === 0 ? <Empty>{t("لا بنود في هذه الموازنة")}</Empty> : (
          <div className="table-wrap">
            <table>
              <thead><tr>
                <th>{t("الحساب")}</th>
                {MONTHS.map((m) => <th key={m} className="num">{m}</th>)}
                <th className="num">{t("إجمالي الموازنة")}</th>
                <th className="num">{t("إجمالي الفعلي")}</th>
                <th className="num">{t("الانحراف")}</th>
              </tr></thead>
              <tbody>
                {(exceptions ? adverse : rep.accounts).map((a) => (
                  <tr key={a.account_id}>
                    <td><b dir="ltr">{a.code}</b> {a.name}</td>
                    {a.months.map((m, i) => (
                      <td key={i} className="num" style={{ fontSize: 12, whiteSpace: "nowrap" }}>
                        {m ? <>{money(m.budget)}<br /><span className="muted">{money(m.actual)}</span></> : "—"}
                      </td>
                    ))}
                    <td className="num">{money(a.total_budget)}</td>
                    <td className="num">{money(a.total_actual)}</td>
                    <td className="num"><Variance v={a.total_variance} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="muted" style={{ fontSize: 12 }}>{t("كل خلية: الموازنة فوق والفعلي تحتها — انحراف موجب = أداء أفضل (توفير/تجاوز هدف)")}</p>
      </div>
    </>
  );
}

export default function Budgets() {
  const { t } = useI18n();
  const list = useFetch(() => api.get<BudgetSummary[]>("/budgets"), "budgets");
  const act = useAction();
  const [selected, setSelected] = useState<number | null>(null);
  const detail = useFetch(
    () => (selected ? api.get<BudgetDetail>(`/budgets/${selected}`) : Promise.resolve(null)),
    `budget-${selected}`,
  );
  const report = useFetch(
    () => (selected ? api.get<BudgetReport>(`/budgets/${selected}/report`) : Promise.resolve(null)),
    `budget-rep-${selected}`,
  );
  const accounts = useFetch(() => api.get<Account[]>("/chart-of-accounts"), "budget-coa");
  const [newYear, setNewYear] = useState(String(new Date().getFullYear() + 1));
  const [fromActuals, setFromActuals] = useState(true);
  const [accId, setAccId] = useState("");
  const [month, setMonth] = useState("1");
  const [amount, setAmount] = useState("");
  const [draft, setDraft] = useState<{ account_id: number; account_code: string; account_name: string; month: number; amount: number }[]>([]);
  const [editing, setEditing] = useState(false);
  const [lineDraft, setLineDraft] = useState<{ budgetId: number; lines: BudgetLine[] } | null>(null);
  const editingLines = lineDraft?.budgetId === selected ? lineDraft.lines : detail.data?.lines ?? [];

  const plAccounts = (accounts.data ?? []).filter((a) => !a.is_group && (a.type === "revenue" || a.type === "expense"));

  const doCreate = () => void act.run(async () => {
    await api.post("/budgets", { year: Number(newYear), from_actuals: fromActuals, lines: draft });
    setDraft([]);
    list.reload();
  });

  const doSaveLines = () => void act.run(async () => {
    if (!selected) return;
    if (!detail.data) return;
    await api.put(`/budgets/${selected}`, {
      lines: editingLines.map((l) => ({ account_id: l.account_id, month: l.month, amount: String(l.amount) })),
    });
    setEditing(false);
    setLineDraft(null);
    detail.reload();
    list.reload();
  });

  const doDelete = (id: number) => void act.run(async () => {
    if (!confirm(t("حذف الموازنة نهائيًا؟"))) return;
    await api.del(`/budgets/${id}`);
    if (selected === id) setSelected(null);
    list.reload();
  });

  const doExport = () => void act.run(() => api.download(`/budgets/${selected}/report/xlsx`, `budget-${detail.data?.year ?? selected}.xlsx`));

  const addDraft = () => void act.run(async () => {
    const a = plAccounts.find((x) => String(x.id) === accId);
    if (!a || !amount) return;
    setDraft((d) => [...d, { account_id: a.id, account_code: a.code, account_name: a.name, month: Number(month), amount: Number(amount) }]);
    setAmount("");
  });

  const addLineToExisting = () => void act.run(async () => {
    if (!selected || !detail.data) return;
    const a = plAccounts.find((x) => String(x.id) === accId);
    if (!a || !amount) return;
    await api.put(`/budgets/${selected}`, {
      lines: [...detail.data.lines, { account_id: a.id, month: Number(month), amount }].map((l) => ({ account_id: l.account_id, month: l.month, amount: String(l.amount) })),
    });
    detail.reload();
    report.reload();
    setAmount("");
  });

  return (
    <>
      <PageHeader title={t("الموازنات")}>
        {selected && (
          <button className="btn" disabled={act.busy} onClick={doExport}>⬇ {t("common.export")}</button>
        )}
      </PageHeader>
      <Alert>{list.error || act.error}</Alert>

      <div className="budget-layout">
        <div>
          {/* إنشاء موازنة */}
          <div className="card card-pad" style={{ marginBottom: 12 }}>
            <h3>{t("موازنة جديدة")}</h3>
            <div style={{ display: "flex", gap: 8, alignItems: "flex-end", flexWrap: "wrap" }}>
              <label className="range-field">
                <span className="field-label">{t("السنة")}</span>
                <input type="number" min={2000} max={2100} value={newYear} onChange={(e) => setNewYear(e.target.value)} style={{ width: 110 }} />
              </label>
              <label style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 13 }}>
                <input type="checkbox" checked={fromActuals} onChange={(e) => setFromActuals(e.target.checked)} />
                {t("توليد من فعلي العام السابق")}
              </label>
            </div>
            <div style={{ display: "flex", gap: 8, alignItems: "flex-end", flexWrap: "wrap", marginTop: 10 }}>
              <label className="range-field">
                <span className="field-label">{t("الحساب")}</span>
                <select value={accId} onChange={(e) => setAccId(e.target.value)} style={{ minWidth: 180 }}>
                  <option value="">{t("اختر حسابًا…")}</option>
                  {plAccounts.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                </select>
              </label>
              <label className="range-field">
                <span className="field-label">{t("الشهر")}</span>
                <select value={month} onChange={(e) => setMonth(e.target.value)}>
                  {MONTHS.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}
                </select>
              </label>
              <label className="range-field">
                <span className="field-label">{t("المبلغ")}</span>
                <input type="number" min={0} value={amount} onChange={(e) => setAmount(e.target.value)} style={{ width: 120 }} />
              </label>
              <button className="btn btn-sm" disabled={!accId || !amount} onClick={addDraft}>➕</button>
            </div>
            {draft.length > 0 && (
              <p className="muted" style={{ fontSize: 12, margin: "8px 0 0" }}>
                {t("بنود جاهزة")}: {num(draft.length)} — {draft.map((d) => `${d.account_code}/شهر${d.month}: ${money(d.amount)}`).join(" · ")}
              </p>
            )}
            <button className="btn btn-primary" style={{ marginTop: 10 }} disabled={act.busy || !newYear} onClick={doCreate}>
              💾 {t("إنشاء الموازنة")}
            </button>
          </div>

          {/* قائمة الموازنات */}
          <div className="card card-pad">
            <h3>{t("الموازنات المحفوظة")}</h3>
            {list.loading ? <Loading /> : (list.data ?? []).length === 0 ? <Empty>{t("لا موازنات بعد")}</Empty> : (
              <div className="table-wrap">
                <table>
                  <thead><tr><th>{t("السنة")}</th><th>{t("الاسم")}</th><th className="num">{t("إجمالي الموازنة")}</th><th></th></tr></thead>
                  <tbody>
                    {(list.data ?? []).map((b) => (
                      <tr key={b.id} style={selected === b.id ? { background: "var(--primary-bg, #eef3ff)" } : undefined}>
                        <td><b>{b.year}</b></td>
                        <td>
                          <button className="linklike" onClick={() => { setSelected(b.id); setEditing(false); setLineDraft(null); }}>{b.name}</button>
                          <div className="muted" style={{ fontSize: 11 }}>{t("بنود")}: {num(b.lines_count)}</div>
                        </td>
                        <td className="num">{money(b.total_budget)}</td>
                        <td className="actions"><button className="btn-delete" disabled={act.busy} onClick={() => doDelete(b.id)}></button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>

        <div>
          {!selected ? <div className="card card-pad"><Empty>{t("اختر موازنة من القائمة لعرض تقريرها")}</Empty></div> : (
            <>
              {detail.loading || report.loading ? <Loading /> : (
                <>
                  {editing && detail.data && (
                    <div className="card card-pad" style={{ marginBottom: 12 }}>
                      <h3>{t("تعديل بنود الموازنة")} — {detail.data.year}</h3>
                      <div style={{ display: "flex", gap: 8, alignItems: "flex-end", flexWrap: "wrap", marginBottom: 10 }}>
                        <label className="range-field">
                          <span className="field-label">{t("الحساب")}</span>
                          <select value={accId} onChange={(e) => setAccId(e.target.value)} style={{ minWidth: 180 }}>
                            <option value="">{t("اختر حسابًا…")}</option>
                            {plAccounts.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
                          </select>
                        </label>
                        <label className="range-field">
                          <span className="field-label">{t("الشهر")}</span>
                          <select value={month} onChange={(e) => setMonth(e.target.value)}>
                            {MONTHS.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}
                          </select>
                        </label>
                        <label className="range-field">
                          <span className="field-label">{t("المبلغ")}</span>
                          <input type="number" min={0} value={amount} onChange={(e) => setAmount(e.target.value)} style={{ width: 120 }} />
                        </label>
                        <button className="btn btn-sm" disabled={!accId || !amount} onClick={addLineToExisting}>➕ {t("إضافة بند")}</button>
                      </div>
                      <div className="table-wrap">
                        <table>
                          <thead><tr><th>{t("الحساب")}</th><th className="num">{t("الشهر")}</th><th className="num">{t("المبلغ")}</th><th></th></tr></thead>
                          <tbody>
                            {editingLines.map((l, i) => (
                              <tr key={i}>
                                <td><b dir="ltr">{l.account_code}</b> {l.account_name}</td>
                                <td className="num">{MONTHS[l.month - 1]}</td>
                                <td className="num">
                                  <input type="number" min={0} value={l.amount} style={{ width: 110 }}
                                    onChange={(e) => {
                                      const v = Number(e.target.value);
                                      setLineDraft({ budgetId: selected!, lines: editingLines.map((x, j) => (j === i ? { ...x, amount: v } : x)) });
                                    }} />
                                </td>
                                <td className="actions">
                                  <button className="btn-delete" onClick={() => {
                                    setLineDraft({ budgetId: selected!, lines: editingLines.filter((_, j) => j !== i) });
                                  }}></button>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
                        <button className="btn btn-primary" disabled={act.busy} onClick={doSaveLines}>💾 {t("حفظ البنود")}</button>
                        <button className="btn" onClick={() => { setEditing(false); setLineDraft(null); }}>{t("إلغاء")}</button>
                      </div>
                    </div>
                  )}
                  {report.data && (
                    <>
                      <div style={{ display: "flex", gap: 8, marginBottom: 8 }}>
                        <button className="btn" onClick={() => {
                          if (editing) setLineDraft(null);
                          else if (selected !== null) setLineDraft({ budgetId: selected, lines: detail.data?.lines ?? [] });
                          setEditing((v) => !v);
                        }}>{editing ? t("عرض التقرير") : `✏️ ${t("تعديل البنود")}`}</button>
                      </div>
                      {!editing && <ReportView rep={report.data} />}
                    </>
                  )}
                </>
              )}
            </>
          )}
        </div>
      </div>
    </>
  );
}
