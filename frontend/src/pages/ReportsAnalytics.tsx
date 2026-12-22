/** التحليلات التنفيذية — لوحة القرار · تقاريري (منشئ مخصص) · التنبيهات الآلية. */
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api";
import { money, num } from "../format";
import { useAction, useFetch } from "../hooks";
import { useI18n } from "../i18n";
import { useAuth } from "../auth";
import { Alert, Empty, Loading, PageHeader } from "../ui";

interface ExecDashboard {
  generated_at: string;
  liquidity: { cash: number; banks: number; total: number };
  sales: { today: number; yesterday: number; today_delta_pct: number | null; month: number; prev_month: number; month_delta_pct: number | null };
  profit: { month: number; prev_month: number; delta_pct: number | null };
  receivables: { overdue_amount: number; overdue_customers: number };
  top_customers: { name: string; orders: number; total: number }[];
  top_products: { sku: string; name: string; quantity: number; revenue: number }[];
  alerts: Record<string, number>;
  budget: { year: number; month_budget: number; month_actual: number; utilization_pct: number | null } | null;
}

interface ComparisonRow { item: string; current: number; previous: number; prev_delta_pct: number | null; same_month_last_year: number; yoy_delta_pct: number | null }
interface Comparison { year: number; month: number; month_label: string; rows: ComparisonRow[] }

interface SavedReport { id: number; name: string; source: string; group_by: string; config: Record<string, unknown>; created_at?: string | null }
interface SavedRun { columns: string[]; rows: (string | number)[][] }

interface AlertRule { id: number; name: string; kind: string; config: Record<string, unknown>; active: boolean; last_fired_at: string | null; last_result: { at: string; count: number; items: { label: string; value: number; detail: string }[] } | null }
interface AlertsRun { run_at: string; rules_evaluated: number; total_triggered: number; results: { rule_id: number; rule_name: string; kind: string; count: number; items: { label: string; value: number; detail: string }[] }[] }

interface AgingRow { party_id: number; name: string; current_total: number; prev_total: number; delta_pct: number | null }
interface AgingComparative { kind: string; as_of: string; prev_as_of: string; rows: AgingRow[]; total_current: number; total_prev: number; total_delta_pct: number | null }

function Kpi({ label, value, sub, tone }: { label: string; value: string; sub?: React.ReactNode; tone?: "ok" | "warn" | "up" | "down" }) {
  const color = tone === "warn" ? "var(--danger, #b91c1c)" : tone === "ok" ? "var(--ok, #15803d)" : undefined;
  return (
    <div className="card kpi">
      <div className="label">{label}</div>
      <div className="value" style={color ? { color } : undefined}>{value}</div>
      {sub && <div className="muted" style={{ fontSize: 12 }}>{sub}</div>}
    </div>
  );
}

function Delta({ pct }: { pct: number | null }) {
  if (pct === null) return <span className="muted">—</span>;
  const up = pct >= 0;
  return (
    <span style={{ color: up ? "var(--ok, #15803d)" : "var(--danger, #b91c1c)", fontWeight: 600 }}>
      {up ? "▲" : "▼"} {Math.abs(pct)}%
    </span>
  );
}

function MiniTable({ title, headers, rows }: { title: string; headers: string[]; rows: (string | number)[][] }) {
  const { t } = useI18n();
  return (
    <div className="card card-pad">
      <h3>{title}</h3>
      {rows.length === 0 ? (
        <Empty>{t("لا بيانات")}</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead><tr>{headers.map((h, i) => <th key={h + i} className={i === 0 ? undefined : "num"}>{h}</th>)}</tr></thead>
            <tbody>
              {rows.map((r, ri) => <tr key={ri}>{r.map((c, ci) => <td key={ci} className={ci === 0 ? undefined : "num"}>{c}</td>)}</tr>)}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ============================================================ 1) اللوحة التنفيذية
function ExecTab() {
  const { t } = useI18n();
  const exec = useFetch(() => api.get<ExecDashboard>("/reports/exec"), "exec-dash");
  const aging = useFetch(() => api.get<AgingComparative>("/reports/aging-comparative/customer"), "aging-comp");
  const download = useAction();
  if (exec.loading || aging.loading) return <Loading />;
  const d = exec.data;
  const ag = aging.data;
  if (!d) return <Alert>{exec.error || aging.error || "—"}</Alert>;
  return (
    <>
      <Alert>{exec.error || aging.error || download.error}</Alert>
      <div style={{ display: "flex", justifyContent: "flex-end", marginBottom: 10 }}>
        <button className="btn" disabled={download.busy} onClick={() => void download.run(() => api.download("/reports/exec/xlsx", "executive-dashboard.xlsx"))}>
          ⬇ {t("common.export")}
        </button>
      </div>
      <div className="grid kpis" style={{ gridTemplateColumns: "repeat(auto-fit,minmax(220px,1fr))", gap: 12, margin: "12px 0" }}>
        <Kpi label={t("إجمالي السيولة")} value={money(d.liquidity.total)} sub={`${t("خزائن")}: ${money(d.liquidity.cash)} · ${t("بنوك")}: ${money(d.liquidity.banks)}`} />
        <Kpi label={t("مبيعات اليوم")} value={money(d.sales.today)} sub={d.sales.today_delta_pct === null ? undefined : <Delta pct={d.sales.today_delta_pct} />} />
        <Kpi label={t("مبيعات الشهر")} value={money(d.sales.month)} sub={<span>{t("الشهر السابق")}: {money(d.sales.prev_month)} {d.sales.month_delta_pct !== null && <Delta pct={d.sales.month_delta_pct} />}</span>} />
        <Kpi label={t("صافي ربح الشهر")} value={money(d.profit.month)} sub={<span>{t("الشهر السابق")}: {money(d.profit.prev_month)} {d.profit.delta_pct !== null && <Delta pct={d.profit.delta_pct} />}</span>} tone={d.profit.month >= 0 ? "ok" : "warn"} />
        <Kpi label={t("ديون متأخرة (+30 يوم)")} value={money(d.receivables.overdue_amount)} sub={`${t("عملاء")}: ${num(d.receivables.overdue_customers)}`} tone={d.receivables.overdue_amount > 0 ? "warn" : undefined} />
        {d.budget && (
          <Kpi
            label={`${t("تحقق الموازنة")} — ${d.budget.year}`}
            value={d.budget.utilization_pct === null ? "—" : `${d.budget.utilization_pct}%`}
            sub={`${t("موازنة الشهر")}: ${money(d.budget.month_budget)} · ${t("الفعلي")}: ${money(d.budget.month_actual)}`}
            tone={d.budget.utilization_pct !== null && d.budget.utilization_pct > 100 ? "warn" : "ok"}
          />
        )}
      </div>

      {Object.keys(d.alerts).length > 0 && (
        <Alert kind="info">
          🔔 {t("إنذارات حية")}:{" "}
          {Object.entries(d.alerts).map(([k, v]) => `${({ credit_limit: t("تجاوز حد ائتماني"), low_stock: t("مخزون منخفض"), overdue_invoice: t("ديون متأخرة"), stale_lead: t("قادة راكدون") }[k] ?? k)}: ${num(v)}`).join(" · ")}
        </Alert>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(340px, 100%),1fr))", gap: 12, margin: "12px 0" }}>
        <MiniTable title={t("أعلى 5 عملاء هذا الشهر")} headers={[t("العميل"), t("الأوامر"), t("الإجمالي")]}
          rows={d.top_customers.map((c) => [c.name, num(c.orders), money(c.total)])} />
        <MiniTable title={t("أعلى 5 أصناف هذا الشهر")} headers={[t("الكود"), t("الصنف"), t("الكمية"), t("الإيراد")]}
          rows={d.top_products.map((p) => [p.sku, p.name, num(p.quantity), money(p.revenue)])} />
      </div>

      {/* أعمار ديون العملاء — مقارنة الشهر الحالي بلقطة نهاية الشهر الماضي */}
      {ag && (
        <MiniTable title={`${t("أعمار ديون العملاء — مقارنة بالشهر الماضي")}`}
          headers={[t("العميل"), t("الحالي"), t("نهاية الشهر الماضي"), t("التغير %")]}
          rows={[
            ...ag.rows.slice(0, 10).map((r) => [r.name, money(r.current_total), money(r.prev_total), <Delta pct={r.delta_pct} /> as unknown as string]),
            [t("الإجمالي"), money(ag.total_current), money(ag.total_prev), <Delta pct={ag.total_delta_pct} /> as unknown as string],
          ]} />
      )}

      <p className="muted" style={{ fontSize: 12 }}>⏱ {t("آخر تحديث")}: {new Date(d.generated_at).toLocaleString()}</p>
    </>
  );
}

// ============================================================ 2) مقارنة الفترات (داخل اللوحة)
export function ComparisonCard() {
  const { t } = useI18n();
  const now = new Date();
  const [ym, setYm] = useState(`${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`);
  const [y, m] = ym.split("-").map(Number);
  const comp = useFetch(() => api.get<Comparison>(`/reports/comparison?year=${y}&month=${m}`), `cmp-${ym}`);
  const download = useAction();
  return (
    <div className="card card-pad">
      <div style={{ display: "flex", gap: 10, alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", marginBottom: 8 }}>
        <h3>{t("مقارنة الفترات")}</h3>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", minWidth: 0, alignItems: "center" }}>
          <input type="month" value={ym} onChange={(e) => setYm(e.target.value)} />
          <button className="btn btn-sm" disabled={download.busy}
            onClick={() => void download.run(() => api.download(`/reports/comparison/xlsx?year=${y}&month=${m}`, `comparison-${ym}.xlsx`))}>
            ⬇ {t("common.export")}
          </button>
        </div>
      </div>
      <Alert>{comp.error || download.error}</Alert>
      {!comp.data ? (comp.loading ? <Loading /> : null) : (
        <div className="table-wrap">
          <table>
            <thead><tr>
              <th>{t("البند")}</th><th className="num">{t("الشهر الحالي")}</th><th className="num">{t("الشهر السابق")}</th>
              <th className="num">{t("التغير %")}</th><th className="num">{t("نفس الشهر العام الماضي")}</th><th className="num">{t("التغير % (سنوي)")}</th>
            </tr></thead>
            <tbody>
              {comp.data.rows.map((r, i) => (
                <tr key={i}>
                  <td>{r.item}</td>
                  <td className="num">{money(r.current)}</td>
                  <td className="num">{money(r.previous)}</td>
                  <td className="num"><Delta pct={r.prev_delta_pct} /></td>
                  <td className="num">{money(r.same_month_last_year)}</td>
                  <td className="num"><Delta pct={r.yoy_delta_pct} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ============================================================ 3) تقاريري — منشئ التقارير
const SOURCES: { value: string; label: string; groups: { value: string; label: string }[] }[] = [
  { value: "sales", label: "المبيعات", groups: [
    { value: "day", label: "باليوم" }, { value: "month", label: "بالشهر" },
    { value: "customer", label: "بالعميل" }, { value: "product", label: "بالصنف" },
    { value: "rep", label: "بالمندوب" }, { value: "invoice", label: "صافي قيمة الفاتورة" }] },
  { value: "purchases", label: "المشتريات", groups: [
    { value: "day", label: "باليوم" }, { value: "month", label: "بالشهر" },
    { value: "supplier", label: "بالمورد" }, { value: "invoice", label: "صافي قيمة الفاتورة" }] },
  { value: "stock", label: "المخزون", groups: [
    { value: "product", label: "بالصنف" }, { value: "warehouse", label: "بالمستودع" }] },
  { value: "journal", label: "الدفتر اليومي", groups: [
    { value: "account", label: "بالحساب" }, { value: "month", label: "بالشهر" }] },
];

function BuilderTab() {
  const { t } = useI18n();
  const canManage = useAuth().can("reports.analytics.builder_manage");
  const list = useFetch(() => api.get<SavedReport[]>("/reports/saved"), "saved-list");
  const act = useAction();
  const [source, setSource] = useState("sales");
  const [groupBy, setGroupBy] = useState("customer");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [name, setName] = useState("");
  const [preview, setPreview] = useState<SavedRun | null>(null);
  const [running, setRunning] = useState<SavedRun | null>(null);
  const groups = SOURCES.find((s) => s.value === source)!.groups;

  const config = () => ({ ...(from ? { date_from: from } : {}), ...(to ? { date_to: to } : {}) });

  const doPreview = () => void act.run(async () => {
    setRunning(null);
    const r = await api.post<SavedRun>("/reports/saved/run-preview", { name: "preview", source, group_by: groupBy, config: config() });
    setPreview(r);
  });

  const doSave = () => void act.run(async () => {
    await api.post("/reports/saved", { name, source, group_by: groupBy, config: config() });
    setName("");
    setPreview(null);
    list.reload();
  });

  const doRun = (rep: SavedReport) => void act.run(async () => {
    setPreview(null);
    setRunning(await api.post<SavedRun>(`/reports/saved/${rep.id}/run`));
  });

  const doDelete = (id: number) => void act.run(async () => { await api.del(`/reports/saved/${id}`); list.reload(); });
  const doRename = (rep: SavedReport, newName: string) => void act.run(async () => {
    if (newName.trim()) await api.patch(`/reports/saved/${rep.id}`, { name: newName.trim() });
    list.reload();
  });

  const shown = running ?? preview;
  return (
    <>
      <Alert>{list.error || act.error}</Alert>
      <div className="card card-pad range-bar">
        <label className="range-field">
          <span className="field-label">{t("المصدر")}</span>
          <select value={source} onChange={(e) => { setSource(e.target.value); setGroupBy(SOURCES.find((s) => s.value === e.target.value)!.groups[0].value); }}>
            {SOURCES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
        </label>
        <label className="range-field">
          <span className="field-label">{t("التجميع")}</span>
          <select value={groupBy} onChange={(e) => setGroupBy(e.target.value)}>
            {groups.map((g) => <option key={g.value} value={g.value}>{g.label}</option>)}
          </select>
        </label>
        <label className="range-field">
          <span className="field-label">{t("من تاريخ")}</span>
          <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
        </label>
        <label className="range-field">
          <span className="field-label">{t("إلى تاريخ")}</span>
          <input type="date" value={to} onChange={(e) => setTo(e.target.value)} />
        </label>
        <button className="btn-view pill-lg" onClick={doPreview}>{t("معاينة")}</button>
      </div>

      {preview && canManage && (
        <div className="card card-pad" style={{ marginBottom: 12 }}>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <input placeholder={t("اسم التقرير")} value={name} onChange={(e) => setName(e.target.value)} style={{ minWidth: 220 }} />
            <button className="btn btn-primary" disabled={!name.trim()} onClick={doSave}>💾 {t("حفظ التقرير")}</button>
          </div>
        </div>
      )}

      {shown && (
        <div className="card card-pad" style={{ marginBottom: 12 }}>
          <h3>{running ? t("نتيجة التشغيل") : t("المعاينة")}</h3>
          {shown.rows.length === 0 ? <Empty>{t("لا بيانات")}</Empty> : (
            <div className="table-wrap">
              <table>
                <thead><tr>{shown.columns.map((c, i) => <th key={c + i} className={i === 0 ? undefined : "num"}>{c}</th>)}</tr></thead>
                <tbody>
                  {shown.rows.map((r, ri) => <tr key={ri}>{r.map((c, ci) => <td key={ci} className={ci === 0 ? undefined : "num"}>{typeof c === "number" ? num(c) : String(c)}</td>)}</tr>)}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      <div className="card card-pad">
        <h3>{t("تقاريري المحفوظة")}</h3>
        {list.loading ? <Loading /> : (list.data ?? []).length === 0 ? <Empty>{t("لا تقارير محفوظة — ابنِ تقريرًا من الأعلى واحفظه")}</Empty> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>{t("الاسم")}</th><th>{t("المصدر")}</th><th>{t("التجميع")}</th><th></th></tr></thead>
              <tbody>
                {(list.data ?? []).map((rep) => (
                  <tr key={rep.id}>
                    <td>{rep.name}</td>
                    <td>{SOURCES.find((s) => s.value === rep.source)?.label ?? rep.source}</td>
                    <td>{SOURCES.find((s) => s.value === rep.source)?.groups.find((g) => g.value === rep.group_by)?.label ?? rep.group_by}</td>
                    <td className="num" style={{ whiteSpace: "nowrap" }}>
                      <button className="btn btn-sm" onClick={() => doRun(rep)}>▶ {t("تشغيل")}</button>{" "}
                      <button className="btn btn-sm" disabled={act.busy} onClick={() => void act.run(() => api.download(`/reports/saved/${rep.id}/run/xlsx`, `custom-${rep.id}.xlsx`))}>⬇ Excel</button>{" "}
                      {canManage && (
                        <>
                          <button className="btn-edit" onClick={() => { const n = prompt(t("الاسم الجديد"), rep.name); if (n !== null) doRename(rep, n); }}></button>{" "}
                          <button className="btn-delete" disabled={act.busy} onClick={() => doDelete(rep.id)}></button>
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );
}

// ============================================================ 4) التنبيهات الآلية
const KINDS: { value: string; label: string }[] = [
  { value: "credit_limit", label: "تجاوز حد ائتماني" },
  { value: "low_stock", label: "مخزون منخفض" },
  { value: "overdue_invoice", label: "ديون متأخرة (+30 يوم)" },
  { value: "stale_lead", label: "قائد راكد بلا متابعة" },
];

function AlertsTab() {
  const { t } = useI18n();
  const list = useFetch(() => api.get<AlertRule[]>("/reports/alerts/rules"), "alert-rules");
  const act = useAction();
  const [name, setName] = useState("");
  const [kind, setKind] = useState("credit_limit");
  const [days, setDays] = useState("");
  const [minAmount, setMinAmount] = useState("");
  const [runResult, setRunResult] = useState<AlertsRun | null>(null);

  const doCreate = () => void act.run(async () => {
    const cfg: Record<string, unknown> = {};
    if (kind === "stale_lead" && days) cfg.days = Number(days);
    if (kind === "overdue_invoice" && minAmount) cfg.min_amount = Number(minAmount);
    await api.post("/reports/alerts/rules", { name, kind, config: cfg });
    setName(""); setDays(""); setMinAmount("");
    list.reload();
  });

  const doRun = () => void act.run(async () => setRunResult(await api.post<AlertsRun>("/reports/alerts/run")));
  const doToggle = (r: AlertRule) => void act.run(async () => { await api.patch(`/reports/alerts/rules/${r.id}`, { active: !r.active }); list.reload(); });
  const doDelete = (id: number) => void act.run(async () => { await api.del(`/reports/alerts/rules/${id}`); list.reload(); });

  return (
    <>
      <Alert>{list.error || act.error}</Alert>
      <div className="card card-pad range-bar">
        <label className="range-field">
          <span className="field-label">{t("اسم القاعدة")}</span>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder={t("مثال: تجاوز الائتمان")} style={{ minWidth: 180 }} />
        </label>
        <label className="range-field">
          <span className="field-label">{t("النوع")}</span>
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            {KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
          </select>
        </label>
        {kind === "stale_lead" && (
          <label className="range-field">
            <span className="field-label">{t("أيام الركود")}</span>
            <input type="number" min={1} value={days} onChange={(e) => setDays(e.target.value)} />
          </label>
        )}
        {kind === "overdue_invoice" && (
          <label className="range-field">
            <span className="field-label">{t("أدنى مبلغ")}</span>
            <input type="number" min={0} value={minAmount} onChange={(e) => setMinAmount(e.target.value)} />
          </label>
        )}
        <button className="btn btn-primary" disabled={!name.trim()} onClick={doCreate}>➕ {t("إضافة قاعدة")}</button>
        <button className="btn" disabled={act.busy} onClick={doRun}>🔔 {t("تشغيل التنبيهات الآن")}</button>
        <button className="btn btn-sm" disabled={act.busy} onClick={() => void act.run(() => api.download("/reports/alerts/run/xlsx", "alerts-run.xlsx"))}>⬇ Excel</button>
      </div>

      {runResult && (
        <div className="card card-pad" style={{ marginBottom: 12 }}>
          <h3>🔔 {t("نتيجة آخر تشغيل")}</h3>
          <p className="muted" style={{ fontSize: 13 }}>
            {t("قواعد قُيِّمت")}: {num(runResult.rules_evaluated)} · {t("إجمالي الإطلاقات")}: <b>{num(runResult.total_triggered)}</b>
          </p>
          {runResult.total_triggered === 0 ? <Empty>{t("لا إطلاقات — كل شيء تحت السيطرة ✅")}</Empty> : (
            <div className="table-wrap">
              <table>
                <thead><tr><th>{t("القاعدة")}</th><th>{t("الشريك")}</th><th className="num">{t("القيمة")}</th><th>{t("التفصيل")}</th></tr></thead>
                <tbody>
                  {runResult.results.flatMap((res) => res.items.map((it, i) => (
                    <tr key={`${res.rule_id}-${i}`}>
                      {i === 0 ? <td rowSpan={res.items.length}>{res.rule_name}</td> : null}
                      <td>{it.label}</td>
                      <td className="num">{num(it.value)}</td>
                      <td>{it.detail}</td>
                    </tr>
                  )))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      <div className="card card-pad">
        <h3>{t("قواعد التنبيه")}</h3>
        {list.loading ? <Loading /> : (list.data ?? []).length === 0 ? <Empty>{t("لا قواعد — أضف أول قاعدة من الأعلى")}</Empty> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>{t("الاسم")}</th><th>{t("النوع")}</th><th>{t("آخر نتيجة")}</th><th></th></tr></thead>
              <tbody>
                {(list.data ?? []).map((r) => (
                  <tr key={r.id}>
                    <td>{r.name}</td>
                    <td>{KINDS.find((k) => k.value === r.kind)?.label ?? r.kind}</td>
                    <td className="muted" style={{ fontSize: 12 }}>
                      {r.last_result ? `${t("إطلاقات")}: ${num(r.last_result.count)} — ${new Date(r.last_result.at).toLocaleString()}` : t("لم تُقيَّم بعد")}
                      {!r.active && ` · ⏸ ${t("موقوفة")}`}
                    </td>
                    <td className="num" style={{ whiteSpace: "nowrap" }}>
                      <button className="btn btn-sm" onClick={() => doToggle(r)}>{r.active ? "⏸" : "▶"}</button>{" "}
                      <button className="btn-delete" disabled={act.busy} onClick={() => doDelete(r.id)}></button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );
}

// ============================================================ الصفحة
export function ReportsAnalytics() {
  const { t } = useI18n();
  const { can } = useAuth();
  const tabs = [
    { key: "exec", label: t("اللوحة التنفيذية"), perm: "reports.analytics.exec", render: () => <><ExecTab /><div style={{ marginTop: 12 }}><ComparisonCard /></div></> },
    { key: "builder", label: t("تقاريري"), perm: "reports.analytics.builder", render: () => <BuilderTab /> },
    { key: "alerts", label: t("التنبيهات الآلية"), perm: "reports.analytics.alerts", render: () => <AlertsTab /> },
  ];
  // التبويب الابتدائي من رابط الإشعار (?tab=alerts) — ربط الإشعار بصفحه
  const [sp] = useSearchParams();
  const [active, setActive] = useState(sp.get("tab") || "exec");
  const current = tabs.find((x) => x.key === active) || tabs[0];
  return (
    <>
      <PageHeader title={t("التحليلات التنفيذية")} />
      <div className="row" style={{ gap: 8, marginBottom: 14, flexWrap: "wrap" }}>
        {tabs.map((x) => (
          <button key={x.key} className={`btn ${current.key === x.key ? "btn-primary" : ""}`} onClick={() => setActive(x.key)}>
            {can(x.perm) ? x.label : `🔒 ${x.label}`}
          </button>
        ))}
      </div>
      {can(current.perm) ? current.render() : <Alert>🔒 {t("تحتاج صلاحية")} <code>{current.perm}</code> {t("لعرض هذا القسم")}</Alert>}
    </>
  );
}
