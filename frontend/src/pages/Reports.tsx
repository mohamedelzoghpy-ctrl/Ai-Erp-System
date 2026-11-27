import { useState } from "react";
import { api, qs } from "../api";
import { dayLabel, money, num } from "../format";
import { useAction, useFetch } from "../hooks";
import { useI18n } from "../i18n";
import type { AgingReport, BalancesReport, DayTotal, InventoryDetailRow, InventoryValuationRow, LowStockItem, Party, Product, ProfitSummary, PurchasesSummary, SalesRep, SalesSummary, StockAnalyticsReport, Warehouse } from "../types";
import { Alert, Empty, Loading, Lookup, PageHeader } from "../ui";

/** YYYY-MM-DD in the browser's local calendar (what the user sees), not UTC. */
function isoDay(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

function daysAgo(n: number): string {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return isoDay(d);
}

/** حالة الفترة المشتركة لتقارير التاريخ (من/إلى + أنماط سريعة + تصدير). */
function useReportRange() {
  const [from, setFrom] = useState(daysAgo(29));
  const [to, setTo] = useState(isoDay(new Date()));
  const download = useAction();
  const rangeValid = !!from && !!to && from <= to;
  const range = qs({ date_from: from, date_to: to });
  const preset = (days: number) => {
    setFrom(daysAgo(days - 1));
    setTo(isoDay(new Date()));
  };
  const thisMonth = () => {
    const now = new Date();
    setFrom(isoDay(new Date(now.getFullYear(), now.getMonth(), 1)));
    setTo(isoDay(now));
  };
  const exportFile = (path: string, name: string) => void download.run(() => api.download(path, name));
  return { from, setFrom, to, setTo, range, rangeValid, preset, thisMonth, exportFile, download };
}

/** شريط الفترة المشترك — من/إلى + أنماط سريعة. */
function RangeBar({ from, setFrom, to, setTo, preset, thisMonth }: ReturnType<typeof useReportRange>) {
  const { t } = useI18n();
  return (
    <div className="card card-pad range-bar">
      <label className="range-field">
        <span className="field-label">{t("من تاريخ")}</span>
        <input type="date" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} />
      </label>
      <label className="range-field">
        <span className="field-label">{t("إلى تاريخ")}</span>
        <input type="date" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} />
      </label>
      <div className="range-presets">
        <button className="btn btn-sm" onClick={() => preset(7)}>{t("آخر 7 أيام")}</button>
        <button className="btn btn-sm" onClick={() => preset(30)}>{t("آخر 30 يوماً")}</button>
        <button className="btn btn-sm" onClick={() => preset(90)}>{t("آخر 90 يوماً")}</button>
        <button className="btn btn-sm" onClick={thisMonth}>{t("هذا الشهر")}</button>
      </div>
    </div>
  );
}

/** كل تقرير في صفحة مستقلة — تُعرض كعناصر في القائمة المنسدلة «التقارير» بالشريط الجانبي. */
export function ReportsSales() {
  const { t } = useI18n();
  const r = useReportRange();
  // نفس أسلوب تقرير المشتريات: مبيعات/مرتجع مبيعات ← العميل ← المورد ← الصنف ← من تاريخ إلى تاريخ
  const [kind, setKind] = useState<"sales" | "sales_returns">("sales");
  const [customer, setCustomer] = useState<{ id: number; name: string } | null>(null);
  const [supplier, setSupplier] = useState<{ id: number; name: string } | null>(null);
  const [product, setProduct] = useState<Product | null>(null);
  const isRet = kind === "sales_returns";
  const salesFiltersLabel = [
    isRet ? t("مرتجع مبيعات") : t("مبيعات"),
    customer ? `${t("العميل")}: ${customer.name}` : "",
    supplier ? `${t("المورد")}: ${supplier.name}` : "",
    product ? `${t("الصنف")}: ${product.name}` : "",
    `${t("من تاريخ")} ${r.from} — ${t("إلى تاريخ")} ${r.to}`,
  ].filter(Boolean).join(" · ");
  return (
    <>
      <PageHeader title={isRet ? t("تقرير مرتجعات المبيعات") : t("تقرير المبيعات")} />
      <div className="card card-pad range-bar" style={{ display: "flex", flexWrap: "wrap", gap: 14, alignItems: "center" }}>
        <div className="range-presets" role="group" aria-label={t("تقرير المبيعات")}>
          <button className={kind === "sales" ? "btn btn-sm btn-primary" : "btn btn-sm"} onClick={() => setKind("sales")}>
            {t("مبيعات")}
          </button>
          <button className={isRet ? "btn btn-sm btn-primary" : "btn btn-sm"} onClick={() => setKind("sales_returns")}>
            {t("مرتجع مبيعات")}
          </button>
        </div>
        <label className="range-field">
          <span className="field-label">{t("العميل")}</span>
          <Lookup<{ id: number; name: string }> path="/customers" value={customer} onChange={setCustomer} label={(c) => c.name} placeholder={t("ابحث عن عميل…")} />
        </label>
        <label className="range-field">
          <span className="field-label">{t("المورد")}</span>
          <Lookup<{ id: number; name: string }> path="/suppliers" value={supplier} onChange={setSupplier} label={(s) => s.name} placeholder={t("ابحث عن مورد…")} />
        </label>
        <label className="range-field">
          <span className="field-label">{t("الصنف")}</span>
          <Lookup<Product>
            path="/products"
            params={{ is_active: true }}
            value={product}
            onChange={setProduct}
            label={(p) => `${p.name} (${p.sku})`}
            text={(p) => p.name}
            placeholder={t("ابحث عن صنف…")}
          />
        </label>
        <label className="range-field">
          <span className="field-label">{t("من تاريخ")}</span>
          <input type="date" value={r.from} max={r.to || undefined} onChange={(e) => r.setFrom(e.target.value)} />
        </label>
        <label className="range-field">
          <span className="field-label">{t("إلى تاريخ")}</span>
          <input type="date" value={r.to} min={r.from || undefined} onChange={(e) => r.setTo(e.target.value)} />
        </label>
        <div className="range-presets">
          <button className="btn btn-sm" onClick={() => r.preset(7)}>{t("آخر 7 أيام")}</button>
          <button className="btn btn-sm" onClick={() => r.preset(30)}>{t("آخر 30 يوماً")}</button>
          <button className="btn btn-sm" onClick={() => r.preset(90)}>{t("آخر 90 يوماً")}</button>
          <button className="btn btn-sm" onClick={r.thisMonth}>{t("هذا الشهر")}</button>
        </div>
      </div>
      <Alert>{r.download.error}</Alert>
      {r.rangeValid ? (
        <SalesTab from={r.from} to={r.to} kind={kind} customerId={customer?.id} supplierId={supplier?.id} productId={product?.id} filtersLabel={salesFiltersLabel} onExport={r.exportFile} busy={r.download.busy} />
      ) : (
        <Alert>{t("اختر فترة صحيحة: تاريخ البداية يجب ألا يتجاوز تاريخ النهاية.")}</Alert>
      )}
    </>
  );
}

export function ReportsProfit() {
  const { t } = useI18n();
  const r = useReportRange();
  return (
    <>
      <PageHeader title={t("تقرير الأرباح")} />
      <RangeBar {...r} />
      <Alert>{r.download.error}</Alert>
      {r.rangeValid ? <ProfitTab range={r.range} from={r.from} to={r.to} onExport={r.exportFile} busy={r.download.busy} /> : <Alert>{t("اختر فترة صحيحة: تاريخ البداية يجب ألا يتجاوز تاريخ النهاية.")}</Alert>}
    </>
  );
}

export function ReportsPurchases() {
  const { t } = useI18n();
  const r = useReportRange();
  // أدوات البحث بالترتيب: مشتريات/مرتجع مشتريات ← المورد ← الصنف ← من تاريخ إلى تاريخ
  const [kind, setKind] = useState<"purchases" | "purchase_returns">("purchases");
  const [supplier, setSupplier] = useState<Party | null>(null);
  const [product, setProduct] = useState<Product | null>(null);
  const isRet = kind === "purchase_returns";
  const purchFiltersLabel = [
    isRet ? t("مرتجع مشتريات") : t("مشتريات"),
    supplier ? `${t("المورد")}: ${supplier.name}` : "",
    product ? `${t("الصنف")}: ${product.name}` : "",
    `${t("من تاريخ")} ${r.from} — ${t("إلى تاريخ")} ${r.to}`,
  ].filter(Boolean).join(" · ");
  return (
    <>
      <PageHeader title={isRet ? t("تقرير مرتجعات المشتريات") : t("تقرير المشتريات")} />
      <div className="card card-pad range-bar" style={{ display: "flex", flexWrap: "wrap", gap: 14, alignItems: "center" }}>
        <div className="range-presets" role="group" aria-label={t("تقرير المشتريات")}>
          <button className={kind === "purchases" ? "btn btn-sm btn-primary" : "btn btn-sm"} onClick={() => setKind("purchases")}>
            {t("مشتريات")}
          </button>
          <button className={isRet ? "btn btn-sm btn-primary" : "btn btn-sm"} onClick={() => setKind("purchase_returns")}>
            {t("مرتجع مشتريات")}
          </button>
        </div>
        <label className="range-field">
          <span className="field-label">{t("المورد")}</span>
          <Lookup<Party> path="/suppliers" value={supplier} onChange={setSupplier} label={(s) => s.name} placeholder={t("ابحث عن مورد…")} />
        </label>
        <label className="range-field">
          <span className="field-label">{t("الصنف")}</span>
          <Lookup<Product>
            path="/products"
            params={{ is_active: true }}
            value={product}
            onChange={setProduct}
            label={(p) => `${p.name} (${p.sku})`}
            text={(p) => p.name}
            placeholder={t("ابحث عن صنف…")}
          />
        </label>
        <label className="range-field">
          <span className="field-label">{t("من تاريخ")}</span>
          <input type="date" value={r.from} max={r.to || undefined} onChange={(e) => r.setFrom(e.target.value)} />
        </label>
        <label className="range-field">
          <span className="field-label">{t("إلى تاريخ")}</span>
          <input type="date" value={r.to} min={r.from || undefined} onChange={(e) => r.setTo(e.target.value)} />
        </label>
        <div className="range-presets">
          <button className="btn btn-sm" onClick={() => r.preset(7)}>{t("آخر 7 أيام")}</button>
          <button className="btn btn-sm" onClick={() => r.preset(30)}>{t("آخر 30 يوماً")}</button>
          <button className="btn btn-sm" onClick={() => r.preset(90)}>{t("آخر 90 يوماً")}</button>
          <button className="btn btn-sm" onClick={r.thisMonth}>{t("هذا الشهر")}</button>
        </div>
      </div>
      <Alert>{r.download.error}</Alert>
      {r.rangeValid ? (
        <PurchasesTab range={r.range} from={r.from} to={r.to} kind={kind} supplierId={supplier?.id} productId={product?.id} filtersLabel={purchFiltersLabel} onExport={r.exportFile} busy={r.download.busy} />
      ) : (
        <Alert>{t("اختر فترة صحيحة: تاريخ البداية يجب ألا يتجاوز تاريخ النهاية.")}</Alert>
      )}
    </>
  );
}

export function ReportsInventory() {
  const { t } = useI18n();
  const r = useReportRange();
  // شريط البحث: المخزن / المورد / الصنف
  const warehouses = useFetch(() => api.get<Warehouse[]>("/warehouses?limit=500"), "inv-wh");
  const [warehouseId, setWarehouseId] = useState("");
  const [supplier, setSupplier] = useState<Party | null>(null);
  const [product, setProduct] = useState<Product | null>(null);
  return (
    <>
      <PageHeader title={t("تقرير المخزون")} />
      <div className="card card-pad range-bar" style={{ display: "flex", flexWrap: "wrap", gap: 14, alignItems: "center" }}>
        <label className="range-field">
          <span className="field-label">{t("المخزن")}</span>
          <select value={warehouseId} onChange={(e) => setWarehouseId(e.target.value)} aria-label={t("المخزن")}>
            <option value="">{t("الكل")}</option>
            {(warehouses.data ?? []).map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </select>
        </label>
        <label className="range-field">
          <span className="field-label">{t("المورد")}</span>
          <Lookup<Party> path="/suppliers" value={supplier} onChange={setSupplier} label={(s) => s.name} placeholder={t("ابحث عن مورد…")} />
        </label>
        <label className="range-field">
          <span className="field-label">{t("الصنف")}</span>
          <Lookup<Product>
            path="/products"
            params={{ is_active: true }}
            value={product}
            onChange={setProduct}
            label={(p) => `${p.name} (${p.sku})`}
            text={(p) => p.name}
            placeholder={t("ابحث عن صنف…")}
          />
        </label>
      </div>
      <Alert>{r.download.error}</Alert>
      <InventoryTab
        warehouseId={warehouseId ? Number(warehouseId) : undefined}
        supplierId={supplier?.id}
        productId={product?.id}
        filtersLabel={
          [warehouseId ? `${t("المخزن")}: ${(warehouses.data ?? []).find((w) => String(w.id) === warehouseId)?.name ?? ""}` : "",
          supplier ? `${t("المورد")}: ${supplier.name}` : "",
          product ? `${t("الصنف")}: ${product.name}` : ""].filter(Boolean).join(" · ") || undefined
        }
        onExport={r.exportFile}
        busy={r.download.busy}
      />
    </>
  );
}

export function ReportsReceivables() {
  const { t } = useI18n();
  const r = useReportRange();
  return (
    <>
      <PageHeader title={t("تقرير مستحقات العملاء")} />
      <Alert>{r.download.error}</Alert>
      <BalancesTab key="receivables" kind="receivables" onExport={r.exportFile} busy={r.download.busy} />
    </>
  );
}

export function ReportsPayables() {
  const { t } = useI18n();
  const r = useReportRange();
  return (
    <>
      <PageHeader title={t("تقرير مستحقات الموردين")} />
      <Alert>{r.download.error}</Alert>
      <BalancesTab key="payables" kind="payables" onExport={r.exportFile} busy={r.download.busy} />
    </>
  );
}

/** تحليلات المخزون (م3): الدوران + الراكد + تصنيف ABC — فترة المبيعات وحد الركود قابلان للضبط. */
export function ReportsStockAnalytics() {
  const { t } = useI18n();
  const [days, setDays] = useState(30);
  const [deadDays, setDeadDays] = useState(90);
  const [deadOnly, setDeadOnly] = useState(false);
  const analytics = useFetch(
    () => api.get<StockAnalyticsReport>(`/reports/stock-analytics?days=${days}&dead_days=${deadDays}`),
    `stock-analytics-${days}-${deadDays}`,
  );
  const download = useAction();
  const rows = (analytics.data?.rows ?? []).filter((r) => !deadOnly || r.is_dead);
  return (
    <>
      <PageHeader title={t("تحليلات المخزون")}>
        <button
          className="btn"
          disabled={download.busy}
          onClick={() => void download.run(() => api.download(`/reports/stock-analytics/xlsx?days=${days}&dead_days=${deadDays}`, "stock-analytics.xlsx"))}
        >
          ⬇ {t("common.export")}
        </button>
      </PageHeader>
      <Alert>{analytics.error || download.error}</Alert>
      <div className="card card-pad range-bar">
        <label className="range-field">
          <span className="field-label">{t("فترة المبيعات")}</span>
          <select value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label={t("فترة المبيعات")}>
            <option value={30}>{t("آخر 30 يوماً")}</option>
            <option value={60}>60 {t("يومًا")}</option>
            <option value={90}>{t("آخر 90 يوماً")}</option>
            <option value={180}>180 {t("يومًا")}</option>
          </select>
        </label>
        <label className="range-field">
          <span className="field-label">{t("حد الركود (بلا بيع)")}</span>
          <select value={deadDays} onChange={(e) => setDeadDays(Number(e.target.value))} aria-label={t("حد الركود (بلا بيع)")}>
            <option value={30}>30 {t("يومًا")}</option>
            <option value={60}>60 {t("يومًا")}</option>
            <option value={90}>90 {t("يومًا")}</option>
            <option value={180}>180 {t("يومًا")}</option>
          </select>
        </label>
        <label className="range-field" style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
          <input type="checkbox" checked={deadOnly} onChange={(e) => setDeadOnly(e.target.checked)} />
          <span className="field-label">{t("الراكد فقط")}</span>
        </label>
      </div>
      {analytics.loading && !analytics.data ? (
        <Loading />
      ) : analytics.data ? (
        <>
          <div className="card card-pad" style={{ display: "flex", gap: 24, flexWrap: "wrap", marginBottom: 14 }}>
            <Kpi label={t("قيمة المخزون")} value={money(analytics.data.summary.total_value)} />
            <Kpi label={t("مبيعات الفترة")} value={money(analytics.data.summary.sold_value_period)} sub={`${days} ${t("يومًا")}`} />
            <Kpi label={t("الأصناف الراكدة")} value={String(analytics.data.summary.dead_count)} sub={`${t("قيمة الراكد")} ${money(analytics.data.summary.dead_value)}`} />
            <Kpi label={t("قيمة فئة A")} value={money(analytics.data.summary.class_a_value)} sub="80%" />
          </div>
          <div className="card table-wrap">
            {rows.length > 0 ? (
              <table>
                <thead>
                  <tr>
                    <th>{t("products.sku")}</th>
                    <th>{t("products.name")}</th>
                    <th className="num">{t("الرصيد")}</th>
                    <th className="num">{t("قيمة المخزون")}</th>
                    <th className="num">{t("مبيعات الفترة")}</th>
                    <th className="num">{t("الدوران")}</th>
                    <th>{t("آخر بيع")}</th>
                    <th className="num">{t("أيام بلا بيع")}</th>
                    <th>ABC</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.product_id} style={r.is_dead ? { background: "rgba(185,28,28,.05)" } : undefined}>
                      <td dir="ltr">{r.sku}</td>
                      <td>{r.name}{r.is_dead && <span className="badge badge-off" style={{ marginInlineStart: 6 }}>💀 {t("راكد")}</span>}</td>
                      <td className="num">{num(r.stock_qty)}</td>
                      <td className="num">{money(r.stock_value)}</td>
                      <td className="num">{num(r.sold_qty)} · {money(r.sold_value)}</td>
                      <td className="num">{r.turnover != null ? num(r.turnover) : "—"}</td>
                      <td>{r.last_sale ? dayLabel(r.last_sale) : "—"}</td>
                      <td className="num">{r.days_idle ?? "—"}</td>
                      <td>
                        <span className={`badge ${r.abc_class === "A" ? "badge-ok" : r.abc_class === "B" ? "badge-warn" : "badge-off"}`}>
                          {r.abc_class ?? "—"}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <Empty>{t("لا أصناف مطابقة")}</Empty>
            )}
          </div>
        </>
      ) : (
        <Loading />
      )}
    </>
  );
}

interface TabProps {
  range: string;
  from: string;
  to: string;
  onExport: (path: string, name: string) => void;
  busy: boolean;
}

function Kpi({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="card kpi">
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      {sub && <div className="sub">{sub}</div>}
    </div>
  );
}

function ExportButton({ onClick, busy, children }: { onClick: () => void; busy: boolean; children: string }) {
  const { t } = useI18n();
  return (
    <button className="btn btn-primary" disabled={busy} onClick={onClick}>
      {busy ? t("جارٍ التجهيز…") : `⬇ ${children}`}
    </button>
  );
}

function DailyBars({ series, label }: { series: DayTotal[]; label: string }) {
  const { t } = useI18n();
  const max = Math.max(1, ...series.map((x) => Number(x.total)));
  return (
    <div className="card card-pad" style={{ marginBottom: 18 }}>
      <h3>{label}</h3>
      {series.length === 0 ? (
        <Empty>{t("لا توجد بيانات في هذه الفترة")}</Empty>
      ) : (
        <div className="bars" role="img" aria-label={label}>
          {series.map((x) => (
            <div className="bar-col" key={x.day} title={`${dayLabel(x.day)}: ${money(x.total)} (${num(x.orders)} ${t("أمر")})`}>
              <div className="bar" style={{ height: `${(Number(x.total) / max) * 100}%` }} />
              <div className="bar-label">{dayLabel(x.day)}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function RankTable({ title, headers, rows }: { title: string; headers: string[]; rows: (string | number)[][] }) {
  const { t } = useI18n();
  return (
    <div className="card card-pad">
      <h3>{title}</h3>
      {rows.length === 0 ? (
        <Empty>{t("لا بيانات")}</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {headers.map((h, i) => (
                  <th key={h} className={i === 0 ? undefined : "num"}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, ri) => (
                <tr key={ri}>
                  {r.map((c, ci) => (
                    <td key={ci} className={ci === 0 ? undefined : "num"}>
                      {c}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function ReportFilter({ icon, label, allLabel, value, onChange, options }: {
  icon: string;
  label: string;
  allLabel: string;
  value: string;
  onChange: (value: string) => void;
  options: { id: number; label: string }[];
}) {
  return (
    <span className={`rf-pill${value ? " active" : ""}`}>
      <span className="rf-icon">{icon}</span>
      <span className="rf-label">{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{allLabel}</option>
        {options.map((option) => <option key={option.id} value={option.id}>{option.label}</option>)}
      </select>
    </span>
  );
}

function SalesTab({ from, to, kind, customerId, supplierId, productId, filtersLabel, onExport, busy }: Omit<TabProps, "range"> & { kind: "sales" | "sales_returns"; customerId?: number; supplierId?: number; productId?: number; filtersLabel?: string }) {
  const { t } = useI18n();
  const isRet = kind === "sales_returns";
  // classification filter options (العميل والمورد والصنف انتقلوا لشريط البحث أعلى الصفحة)
  const users = useFetch(() => api.get<{ id: number; username: string; full_name: string }[]>("/auth/users"), "sales-users");
  const reps = useFetch(() => api.get<SalesRep[]>("/reps"), "sales-reps");

  const [userId, setUserId] = useState("");
  const [repId, setRepId] = useState("");

  const fq = qs({
    date_from: from,
    date_to: to,
    top: 10,
    kind,
    ...(customerId ? { customer_id: customerId } : {}),
    ...(productId ? { product_id: productId } : {}),
    ...(supplierId ? { supplier_id: supplierId } : {}),
    ...(userId ? { user_id: userId } : {}),
    ...(repId ? { rep_id: repId } : {}),
  });
  const data = useFetch(() => api.get<SalesSummary>(`/reports/sales-summary${fq}`), `sales${fq}`);
  const s = data.data;
  const avg = s && s.orders > 0 ? Number(s.total) / s.orders : 0;
  const [printing, setPrinting] = useState(false);

  // طباعة التقرير كاملًا (ملخص + سلسلة يومية + جداول) بنفس آلية الطباعة الموحدة
  const printReport = () => {
    if (!s) return;
    setPrinting(true);
    try {
      const f = document.createElement("iframe"); f.style.cssText = "position:fixed;right:0;bottom:0;border:0;width:0;height:0;"; document.body.appendChild(f); const w = f.contentWindow;
      if (!w) return;
      const title = isRet ? t("تقرير مرتجعات المبيعات") : t("تقرير المبيعات");
      w.document.write(`<!doctype html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>${title}</title>
        <style>
          body { font-family: Tahoma, Arial, sans-serif; padding: 16px; }
          h1 { text-align: center; font-size: 20px; }
          h2 { text-align: center; font-weight: normal; font-size: 13px; color: #444; }
          h3 { font-size: 14px; margin: 16px 0 6px; }
          table { width: 100%; border-collapse: collapse; margin-top: 6px; }
          th, td { border: 1px solid #999; padding: 5px 8px; text-align: center; font-size: 12px; }
          th { background: #eee; }
        </style></head><body>
        <h1>${title}</h1>
        ${filtersLabel ? `<h2>${filtersLabel}</h2>` : ""}
        <h3>${t("الملخص")}</h3>
        <table><tbody>
          <tr><th>${isRet ? t("إجمالي مرتجعات المبيعات") : t("إجمالي المبيعات")}</th><td>${money(s.total)}</td></tr>
          <tr><th>${isRet ? t("عدد المرتجعات") : t("عدد الأوامر المؤكدة")}</th><td>${num(s.orders)}</td></tr>
          <tr><th>${isRet ? t("متوسط قيمة المرتجع") : t("متوسط قيمة الأمر")}</th><td>${money(avg)}</td></tr>
        </tbody></table>
        <h3>${isRet ? t("المرتجعات اليومية (حسب تاريخ الإرجاع)") : t("المبيعات اليومية")}</h3>
        <table><thead><tr><th>${t("common.date") ?? "التاريخ"}</th><th>${isRet ? t("عدد المرتجعات") : t("الأوامر")}</th><th>${t("الإجمالي")}</th></tr></thead>
        <tbody>${s.by_day.map((d) => `<tr><td>${d.day}</td><td>${num(d.orders)}</td><td>${money(d.total)}</td></tr>`).join("") || `<tr><td colspan="3">—</td></tr>`}</tbody></table>
        <h3>${isRet ? t("الأكثر إرجاعًا") : t("الأكثر مبيعاً")}</h3>
        <table><thead><tr><th>${t("الكود")}</th><th>${t("المنتج")}</th><th>${t("الكمية")}</th><th>${isRet ? t("قيمة المرتجع") : t("الإيراد")}</th></tr></thead>
        <tbody>${s.top_products.map((p) => `<tr><td dir="ltr">${p.sku}</td><td>${p.name}</td><td>${num(p.quantity_sold)}</td><td>${money(p.revenue)}</td></tr>`).join("") || `<tr><td colspan="4">—</td></tr>`}</tbody></table>
        <h3>${t("أفضل العملاء")}</h3>
        <table><thead><tr><th>${t("العميل")}</th><th>${isRet ? t("عدد المرتجعات") : t("الأوامر")}</th><th>${t("الإجمالي")}</th></tr></thead>
        <tbody>${s.by_customer.map((c) => `<tr><td>${c.customer_name}</td><td>${num(c.orders)}</td><td>${money(c.total)}</td></tr>`).join("") || `<tr><td colspan="3">—</td></tr>`}</tbody></table>
        <h3>${t("المبيعات حسب الكاشير")}</h3>
        <table><thead><tr><th>${t("الكاشير")}</th><th>${isRet ? t("عدد المرتجعات") : t("الأوامر")}</th><th>${t("الإجمالي")}</th></tr></thead>
        <tbody>${s.by_cashier.map((c) => `<tr><td>${c.username ?? t("غير مسجّل")}</td><td>${num(c.orders)}</td><td>${money(c.total)}</td></tr>`).join("") || `<tr><td colspan="3">—</td></tr>`}</tbody></table>
        <h3>${t("المبيعات حسب مورد الصنف")}</h3>
        <table><thead><tr><th>${t("المورد")}</th><th>${isRet ? t("عدد المرتجعات") : t("الأوامر")}</th><th>${t("الإجمالي")}</th></tr></thead>
        <tbody>${s.by_product_supplier.map((c) => `<tr><td>${c.supplier_name}</td><td>${num(c.orders)}</td><td>${money(c.total)}</td></tr>`).join("") || `<tr><td colspan="3">—</td></tr>`}</tbody></table>
        </body></html>`);
      w.document.close(); w.focus(); setTimeout(() => { try { w.print(); } catch { /* ignore */ } }, 400); w.addEventListener("afterprint", () => setTimeout(() => f.remove(), 500)); setTimeout(() => f.remove(), 120000);
    } finally {
      setPrinting(false);
    }
  };



  return (
    <>
      <div className="report-filters">
        <span className="rf-title">{t("🏷️ تصنيف التقرير")}</span>
        <ReportFilter icon="🧾" label={t("البائع / المستخدم")} allLabel={t("الكل")} value={userId} onChange={setUserId} options={(users.data ?? []).map((u) => ({ id: u.id, label: u.full_name || u.username }))} />
        <ReportFilter icon="🧑‍💼" label={t("المندوب")} allLabel={t("الكل")} value={repId} onChange={setRepId} options={(reps.data ?? []).map((r) => ({ id: r.id, label: r.name }))} />
        <button type="button" className="rf-clear" onClick={() => { setUserId(""); setRepId(""); }} disabled={!userId && !repId}>
          {t("✕ مسح التصنيف")}
        </button>
      </div>
      <div className="page-actions" style={{ marginBottom: 14 }}>
        <ExportButton busy={busy} onClick={() => onExport(`/reports/sales-summary/xlsx${fq}`, `${isRet ? "report-sales-returns" : "report-sales"}-${from}_${to}.xlsx`)}>
          {t("تصدير Excel")}
        </ExportButton>
        <button className="btn-print pill-lg" disabled={printing || !s} onClick={printReport}>
          {printing ? t("… جارٍ التجهيز") : t("طباعة")}
        </button>
      </div>
      <Alert>{data.error}</Alert>
      {data.loading && !s ? (
        <Loading />
      ) : (
        s && (
          <>
            <div className="kpis">
              <Kpi label={isRet ? t("إجمالي مرتجعات المبيعات") : t("إجمالي المبيعات")} value={money(s.total)} />
              <Kpi label={isRet ? t("عدد المرتجعات") : t("عدد الأوامر المؤكدة")} value={num(s.orders)} />
              <Kpi label={isRet ? t("متوسط قيمة المرتجع") : t("متوسط قيمة الأمر")} value={money(avg)} />
            </div>
            <DailyBars series={s.by_day} label={isRet ? t("المرتجعات اليومية (حسب تاريخ الإرجاع)") : t("المبيعات اليومية")} />
            <div className="grid-2">
              <RankTable
                title={isRet ? t("الأكثر إرجاعًا") : t("الأكثر مبيعاً")}
                headers={[t("المنتج"), t("الكمية"), isRet ? t("قيمة المرتجع") : t("الإيراد")]}
                rows={s.top_products.map((p) => [`${p.name} (${p.sku})`, num(p.quantity_sold), money(p.revenue)])}
              />
              <RankTable
                title={t("أفضل العملاء")}
                headers={[t("العميل"), isRet ? t("عدد المرتجعات") : t("الأوامر"), t("الإجمالي")]}
                rows={s.by_customer.map((c) => [c.customer_name, num(c.orders), money(c.total)])}
              />
            </div>
            <RankTable
              title={t("المبيعات حسب الكاشير")}
              headers={[t("الكاشير"), isRet ? t("عدد المرتجعات") : t("الأوامر"), t("الإجمالي")]}
              rows={s.by_cashier.map((c) => [c.username ?? t("غير مسجّل"), num(c.orders), money(c.total)])}
            />
            <RankTable
              title={t("المبيعات حسب مورد الصنف")}
              headers={[t("المورد"), isRet ? t("عدد المرتجعات") : t("الأوامر"), t("الإجمالي")]}
              rows={s.by_product_supplier.map((c) => [c.supplier_name, num(c.orders), money(c.total)])}
            />
          </>
        )
      )}
    </>
  );
}

function ProfitTab({ range, from, to, onExport, busy }: TabProps) {
  const { t } = useI18n();
  const q = qs({ date_from: from, date_to: to });
  const data = useFetch(() => api.get<ProfitSummary>(`/reports/profit${q}`), `profit${q}`);
  const s = data.data;
  const pct = (v: string | null) => (v === null ? "—" : `${v}%`);

  return (
    <>
      <div className="page-actions" style={{ marginBottom: 14 }}>
        <ExportButton busy={busy} onClick={() => onExport(`/reports/profit/xlsx${range}`, `report-profit-${from}_${to}.xlsx`)}>
          {t("تصدير Excel")}
        </ExportButton>
      </div>
      <Alert>{data.error}</Alert>
      {data.loading && !s ? (
        <Loading />
      ) : (
        s && (
          <>
            <div className="kpis">
              <Kpi label={t("صافي الإيراد")} value={money(s.revenue)} />
              <Kpi label={t("تكلفة البضاعة المباعة")} value={money(s.cost)} />
              <Kpi label={t("مجمل الربح")} value={money(s.profit)} />
              <Kpi label={t("هامش الربح")} value={pct(s.margin_pct)} />
            </div>
            <p className="muted">
              {t("المبيعات ")}{money(s.sales)}{t(" − المرتجعات ")}{money(s.returns)}{t(". التكلفة محسوبة بسعر التكلفة وقت البيع.")}
            </p>
            <RankTable
              title={t("الربح حسب المنتج")}
              headers={[t("المنتج"), t("الكمية"), t("الإيراد"), t("التكلفة"), t("الربح"), t("الهامش")]}
              rows={s.by_product.map((r) => [`${r.name} (${r.sku})`, num(r.quantity), money(r.revenue), money(r.cost), money(r.profit), pct(r.margin_pct)])}
            />
          </>
        )
      )}
    </>
  );
}

function PurchasesTab({ from, to, kind, supplierId, productId, filtersLabel, onExport, busy }: TabProps & { kind: "purchases" | "purchase_returns"; supplierId?: number; productId?: number; filtersLabel?: string }) {
  const { t } = useI18n();
  const isRet = kind === "purchase_returns";
  const q = qs({ date_from: from, date_to: to, top: 10, kind, supplier_id: supplierId, product_id: productId });
  const data = useFetch(() => api.get<PurchasesSummary>(`/reports/purchases-summary${q}`), `purch${q}`);
  const s = data.data;
  const avg = s && s.orders > 0 ? Number(s.total) / s.orders : 0;
  const xlsxQ = qs({ date_from: from, date_to: to, top: 50, kind, supplier_id: supplierId, product_id: productId });
  const [printing, setPrinting] = useState(false);

  // طباعة التقرير كاملًا (ملخص + سلسلة يومية + جداول) بنفس آلية الطباعة الموحدة
  const printReport = () => {
    if (!s) return;
    setPrinting(true);
    try {
      const f = document.createElement("iframe"); f.style.cssText = "position:fixed;right:0;bottom:0;border:0;width:0;height:0;"; document.body.appendChild(f); const w = f.contentWindow;
      if (!w) return;
      const title = isRet ? t("تقرير مرتجعات المشتريات") : t("تقرير المشتريات");
      w.document.write(`<!doctype html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>${title}</title>
        <style>
          body { font-family: Tahoma, Arial, sans-serif; padding: 16px; }
          h1 { text-align: center; font-size: 20px; }
          h2 { text-align: center; font-weight: normal; font-size: 13px; color: #444; }
          h3 { font-size: 14px; margin: 16px 0 6px; }
          table { width: 100%; border-collapse: collapse; margin-top: 6px; }
          th, td { border: 1px solid #999; padding: 5px 8px; text-align: center; font-size: 12px; }
          th { background: #eee; }
        </style></head><body>
        <h1>${title}</h1>
        ${filtersLabel ? `<h2>${filtersLabel}</h2>` : ""}
        <h3>${t("الملخص")}</h3>
        <table><tbody>
          <tr><th>${isRet ? t("إجمالي مرتجعات المشتريات") : t("إجمالي المشتريات")}</th><td>${money(s.total)}</td></tr>
          <tr><th>${isRet ? t("عدد المرتجعات") : t("عدد الأوامر المستلمة")}</th><td>${num(s.orders)}</td></tr>
          <tr><th>${isRet ? t("متوسط قيمة المرتجع") : t("متوسط قيمة الأمر")}</th><td>${money(avg)}</td></tr>
        </tbody></table>
        <h3>${isRet ? t("المرتجعات اليومية (حسب تاريخ الإرجاع)") : t("المشتريات اليومية (حسب تاريخ الاستلام)")}</h3>
        <table><thead><tr><th>${t("common.date") ?? "التاريخ"}</th><th>${isRet ? t("عدد المرتجعات") : t("الأوامر")}</th><th>${t("الإجمالي")}</th></tr></thead>
        <tbody>${s.by_day.map((d) => `<tr><td>${d.day}</td><td>${num(d.orders)}</td><td>${money(d.total)}</td></tr>`).join("") || `<tr><td colspan="3">—</td></tr>`}</tbody></table>
        <h3>${isRet ? t("الأكثر إرجاعًا") : t("الأكثر شراءً")}</h3>
        <table><thead><tr><th>${t("الكود")}</th><th>${t("المنتج")}</th><th>${isRet ? t("الكمية المرتجعة") : t("الكمية")}</th><th>${t("الإنفاق")}</th></tr></thead>
        <tbody>${s.top_products.map((p) => `<tr><td dir="ltr">${p.sku}</td><td>${p.name}</td><td>${num(p.quantity_bought)}</td><td>${money(p.spend)}</td></tr>`).join("") || `<tr><td colspan="4">—</td></tr>`}</tbody></table>
        <h3>${t("أكبر الموردين")}</h3>
        <table><thead><tr><th>${t("المورد")}</th><th>${isRet ? t("عدد المرتجعات") : t("الأوامر")}</th><th>${t("الإجمالي")}</th></tr></thead>
        <tbody>${s.by_supplier.map((x) => `<tr><td>${x.supplier_name}</td><td>${num(x.orders)}</td><td>${money(x.total)}</td></tr>`).join("") || `<tr><td colspan="3">—</td></tr>`}</tbody></table>
        </body></html>`);
      w.document.close(); w.focus(); setTimeout(() => { try { w.print(); } catch { /* ignore */ } }, 400); w.addEventListener("afterprint", () => setTimeout(() => f.remove(), 500)); setTimeout(() => f.remove(), 120000);
    } finally {
      setPrinting(false);
    }
  };

  return (
    <>
      <div className="page-actions" style={{ marginBottom: 14 }}>
        <ExportButton busy={busy} onClick={() => onExport(`/reports/purchases-summary/xlsx${xlsxQ}`, `${isRet ? "report-purchase-returns" : "report-purchases"}-${from}_${to}.xlsx`)}>
          {t("تصدير Excel")}
        </ExportButton>
        <button className="btn-print pill-lg" disabled={printing || !s} onClick={printReport}>
          {printing ? t("… جارٍ التجهيز") : t("طباعة")}
        </button>
      </div>
      <Alert>{data.error}</Alert>
      {data.loading && !s ? (
        <Loading />
      ) : (
        s && (
          <>
            <div className="kpis">
              <Kpi label={isRet ? t("إجمالي مرتجعات المشتريات") : t("إجمالي المشتريات")} value={money(s.total)} />
              <Kpi label={isRet ? t("عدد المرتجعات") : t("عدد الأوامر المستلمة")} value={num(s.orders)} />
              <Kpi label={isRet ? t("متوسط قيمة المرتجع") : t("متوسط قيمة الأمر")} value={money(avg)} />
            </div>
            <DailyBars series={s.by_day} label={isRet ? t("المرتجعات اليومية (حسب تاريخ الإرجاع)") : t("المشتريات اليومية (حسب تاريخ الاستلام)")} />
            <div className="grid-2">
              <RankTable
                title={isRet ? t("الأكثر إرجاعًا") : t("الأكثر شراءً")}
                headers={[t("المنتج"), isRet ? t("الكمية المرتجعة") : t("الكمية"), t("الإنفاق")]}
                rows={s.top_products.map((p) => [`${p.name} (${p.sku})`, num(p.quantity_bought), money(p.spend)])}
              />
              <RankTable
                title={t("أكبر الموردين")}
                headers={[t("المورد"), isRet ? t("عدد المرتجعات") : t("الأوامر"), t("الإجمالي")]}
                rows={s.by_supplier.map((x) => [x.supplier_name, num(x.orders), money(x.total)])}
              />
            </div>
          </>
        )
      )}
    </>
  );
}

function InventoryTab({ warehouseId, supplierId, productId, filtersLabel, onExport, busy }: { warehouseId?: number; supplierId?: number; productId?: number; filtersLabel?: string; onExport: (path: string, name: string) => void; busy: boolean }) {
  const { t } = useI18n();
  const hasFilters = warehouseId != null || supplierId != null || productId != null;
  const valuation = useFetch(() => api.get<InventoryValuationRow[]>("/reports/inventory-valuation"), "inv-val");
  const low = useFetch(() => api.get<LowStockItem[]>("/reports/low-stock"), "inv-low");
  // عند تفعيل أي فلتر: نجيب الصفوف التفصيلية (صنف × مخزن) المطابقة
  const detail = useFetch(
    () =>
      hasFilters
        ? api.get<InventoryDetailRow[]>(`/reports/inventory-valuation/detail${qs({ warehouse_id: warehouseId, supplier_id: supplierId, product_id: productId })}`)
        : Promise.resolve([]),
    `inv-detail-${warehouseId ?? 0}-${supplierId ?? 0}-${productId ?? 0}`,
  );
  const totalCost = (valuation.data ?? []).reduce((s, r) => s + Number(r.cost_value), 0);
  const totalSale = (valuation.data ?? []).reduce((s, r) => s + Number(r.sale_value), 0);
  const dRows = detail.data ?? [];
  const dCost = dRows.reduce((s, r) => s + r.cost_value, 0);
  const dSale = dRows.reduce((s, r) => s + r.sale_value, 0);
  const [printing, setPrinting] = useState(false);

  // طباعة التقرير (الملخص العام أو التفاصيل المفلترة) بنفس آلية الطباعة الموحدة
  const printReport = () => {
    setPrinting(true);
    try {
      const f = document.createElement("iframe"); f.style.cssText = "position:fixed;right:0;bottom:0;border:0;width:0;height:0;"; document.body.appendChild(f); const w = f.contentWindow;
      if (!w) return;
      const title = t("تقرير المخزون");
      const kpis = hasFilters
        ? `<tr><th>${t("قيمة المخزون بالتكلفة")}</th><td>${money(dCost)}</td></tr>
           <tr><th>${t("قيمة المخزون بسعر البيع")}</th><td>${money(dSale)}</td></tr>
           <tr><th>${t("هامش محتمل: ")}</th><td>${money(dSale - dCost)}</td></tr>
           <tr><th>${t("عدد السجلات")}</th><td>${num(dRows.length)}</td></tr>`
        : `<tr><th>${t("قيمة المخزون بالتكلفة")}</th><td>${money(totalCost)}</td></tr>
           <tr><th>${t("قيمة المخزون بسعر البيع")}</th><td>${money(totalSale)}</td></tr>
           <tr><th>${t("هامش محتمل: ")}</th><td>${money(totalSale - totalCost)}</td></tr>
           <tr><th>${t("منتجات تحت حد الطلب")}</th><td>${num(low.data?.length ?? 0)}</td></tr>`;
      const body = hasFilters
        ? `<h3>${t("تفاصيل المخزون")}</h3>
           <table><thead><tr><th>${t("الصنف")}</th><th>${t("المخزن")}</th><th>${t("الكمية")}</th><th>${t("التكلفة")}</th><th>${t("سعر البيع")}</th><th>${t("قيمة التكلفة")}</th><th>${t("قيمة البيع")}</th></tr></thead>
           <tbody>${dRows.map((r) => `<tr><td>${r.name} <span dir="ltr">(${r.sku})</span></td><td>${r.warehouse_name}</td><td>${num(r.quantity)}</td><td>${money(r.cost_price)}</td><td>${money(r.sale_price)}</td><td>${money(r.cost_value)}</td><td>${money(r.sale_value)}</td></tr>`).join("") || `<tr><td colspan="7">—</td></tr>`}</tbody></table>`
        : `<h3>${t("قيمة المخزون لكل مخزن")}</h3>
           <table><thead><tr><th>${t("المخزن")}</th><th>${t("الوحدات")}</th><th>${t("بالتكلفة")}</th><th>${t("بسعر البيع")}</th></tr></thead>
           <tbody>${(valuation.data ?? []).map((r) => `<tr><td>${r.warehouse_name ?? t("بدون مخزن")}</td><td>${num(r.units)}</td><td>${money(r.cost_value)}</td><td>${money(r.sale_value)}</td></tr>`).join("") || `<tr><td colspan="4">—</td></tr>`}</tbody></table>
           <h3>${t("نقص المخزون")}</h3>
           <table><thead><tr><th>${t("المنتج")}</th><th>${t("المتاح")}</th><th>${t("حد الطلب")}</th><th>${t("العجز")}</th></tr></thead>
           <tbody>${(low.data ?? []).map((p) => `<tr><td>${p.name} <span dir="ltr">(${p.sku})</span></td><td>${num(p.quantity)}</td><td>${num(p.reorder_level)}</td><td>${num(p.shortfall)}</td></tr>`).join("") || `<tr><td colspan="4">—</td></tr>`}</tbody></table>`;
      w.document.write(`<!doctype html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>${title}</title>
        <style>
          body { font-family: Tahoma, Arial, sans-serif; padding: 16px; }
          h1 { text-align: center; font-size: 20px; }
          h2 { text-align: center; font-weight: normal; font-size: 13px; color: #444; }
          h3 { font-size: 14px; margin: 16px 0 6px; }
          table { width: 100%; border-collapse: collapse; margin-top: 6px; }
          th, td { border: 1px solid #999; padding: 5px 8px; text-align: center; font-size: 12px; }
          th { background: #eee; }
        </style></head><body>
        <h1>${title}</h1>
        ${filtersLabel && hasFilters ? `<h2>${filtersLabel}</h2>` : ""}
        <h3>${t("الملخص")}</h3>
        <table><tbody>${kpis}</tbody></table>
        ${body}
        </body></html>`);
      w.document.close(); w.focus(); setTimeout(() => { try { w.print(); } catch { /* ignore */ } }, 400); w.addEventListener("afterprint", () => setTimeout(() => f.remove(), 500)); setTimeout(() => f.remove(), 120000);
    } finally {
      setPrinting(false);
    }
  };

  if (hasFilters) {
    return (
      <>
        <div className="page-actions" style={{ marginBottom: 14 }}>
          <ExportButton busy={busy} onClick={() => onExport("/reports/inventory-valuation/xlsx", "report-inventory-valuation.xlsx")}>
            {t("تصدير قيمة المخزون Excel")}
          </ExportButton>
          <ExportButton busy={busy} onClick={() => onExport("/reports/low-stock/xlsx", "report-low-stock.xlsx")}>
            {t("تصدير النقص Excel")}
          </ExportButton>
          <button className="btn-print pill-lg" disabled={printing} onClick={printReport}>
            {printing ? t("… جارٍ التجهيز") : t("طباعة")}
          </button>
        </div>
        <Alert>{detail.error}</Alert>
        {detail.loading ? (
          <Loading />
        ) : (
          <>
            <div className="kpis">
              <Kpi label={t("قيمة المخزون بالتكلفة")} value={money(dCost)} />
              <Kpi label={t("قيمة المخزون بسعر البيع")} value={money(dSale)} sub={`${t("هامش محتمل: ")}${money(dSale - dCost)}`} />
              <Kpi label={t("عدد السجلات")} value={num(dRows.length)} />
            </div>
            <RankTable
              title={t("تفاصيل المخزون")}
              headers={[t("الصنف"), t("المخزن"), t("الكمية"), t("التكلفة"), t("سعر البيع"), t("قيمة التكلفة"), t("قيمة البيع")]}
              rows={dRows.map((r) => [`${r.name} (${r.sku})`, r.warehouse_name, num(r.quantity), money(r.cost_price), money(r.sale_price), money(r.cost_value), money(r.sale_value)])}
            />
          </>
        )}
      </>
    );
  }

  return (
    <>
      <div className="page-actions" style={{ marginBottom: 14 }}>
        <ExportButton busy={busy} onClick={() => onExport("/reports/inventory-valuation/xlsx", "report-inventory-valuation.xlsx")}>
          {t("تصدير قيمة المخزون Excel")}
        </ExportButton>
        <ExportButton busy={busy} onClick={() => onExport("/reports/low-stock/xlsx", "report-low-stock.xlsx")}>
          {t("تصدير النقص Excel")}
        </ExportButton>
        <button className="btn-print pill-lg" disabled={printing} onClick={printReport}>
          {printing ? t("… جارٍ التجهيز") : t("طباعة")}
        </button>
      </div>
      <Alert>{valuation.error || low.error}</Alert>
      {valuation.loading && !valuation.data ? (
        <Loading />
      ) : (
        <div className="kpis">
          <Kpi label={t("قيمة المخزون بالتكلفة")} value={money(totalCost)} />
          <Kpi label={t("قيمة المخزون بسعر البيع")} value={money(totalSale)} sub={`${t("هامش محتمل: ")}${money(totalSale - totalCost)}`} />
          <Kpi label={t("منتجات تحت حد الطلب")} value={num(low.data?.length ?? 0)} />
        </div>
      )}
      <div className="grid-2">
        <RankTable
          title={t("قيمة المخزون لكل مخزن")}
          headers={[t("المخزن"), t("الوحدات"), t("بالتكلفة"), t("بسعر البيع")]}
          rows={(valuation.data ?? []).map((r) => [r.warehouse_name ?? t("بدون مخزن"), num(r.units), money(r.cost_value), money(r.sale_value)])}
        />
        <RankTable
          title={t("نقص المخزون")}
          headers={[t("المنتج"), t("المتاح"), t("حد الطلب"), t("العجز")]}
          rows={(low.data ?? []).map((p) => [`${p.name} (${p.sku})`, num(p.quantity), num(p.reorder_level), num(p.shortfall)])}
        />
      </div>
    </>
  );
}

function BalancesTab({ kind, onExport, busy }: { kind: "receivables" | "payables"; onExport: (path: string, name: string) => void; busy: boolean }) {
  const { t } = useI18n();
  const isRec = kind === "receivables";
  const [view, setView] = useState<"balances" | "aging">("balances");
  const data = useFetch(() => api.get<BalancesReport>(`/reports/${kind}`), `bal-${kind}`);
  const r = data.data;
  const suffix = view === "aging" ? "/aging" : "";
  return (
    <>
      <div className="page-actions" style={{ marginBottom: 14 }}>
        <select value={view} onChange={(e) => setView(e.target.value as typeof view)} aria-label={t("نوع العرض")}>
          <option value="balances">{t("الأرصدة")}</option>
          <option value="aging">{t("أعمار الديون")}</option>
        </select>
        <ExportButton busy={busy} onClick={() => onExport(`/reports/${kind}${suffix}/xlsx`, `report-${kind}${view === "aging" ? "-aging" : ""}.xlsx`)}>
          {t("تصدير Excel")}
        </ExportButton>
      </div>
      {view === "aging" && <AgingTable kind={kind} />}
      <Alert>{data.error}</Alert>
      {view === "balances" && (data.loading && !r ? (
        <Loading />
      ) : (
        r && (
          <>
            <div className="kpis">
              <Kpi label={isRec ? t("إجمالي المستحق على العملاء") : t("إجمالي المستحق للموردين")} value={money(r.total)} sub={`${num(r.rows.filter((x) => Number(x.balance) > 0).length)} ${isRec ? t("عميل") : t("مورد")} ${t("عليهم رصيد")}`} />
            </div>
            <RankTable
              title={isRec ? t("أرصدة العملاء (الأعلى أولاً)") : t("أرصدة الموردين (الأعلى أولاً)")}
              headers={[isRec ? t("العميل") : t("المورد"), t("الهاتف"), t("الرصيد")]}
              rows={r.rows.map((x) => [x.name, x.phone ?? "—", money(x.balance)])}
            />
          </>
        )
      ))}
    </>
  );
}

function AgingTable({ kind }: { kind: "receivables" | "payables" }) {
  const { t } = useI18n();
  const data = useFetch(() => api.get<AgingReport>(`/reports/${kind}/aging`), `aging-${kind}`);
  const a = data.data;
  const isRec = kind === "receivables";
  if (data.error) return <Alert>{data.error}</Alert>;
  if (!a) return <Loading />;
  const cols = [t("أول المدة"), t("0–30 يوماً"), t("31–60 يوماً"), t("61–90 يوماً"), t("أكثر من 90"), t("الإجمالي")];
  const sum = [a.total_opening, a.total_current, a.total_d31_60, a.total_d61_90, a.total_d90_plus, a.total_total];
  return (
    <div className="card card-pad">
      <h3>{isRec ? t("أعمار ديون العملاء") : t("أعمار ديون الموردين")} ({t("حتى ")}{a.as_of})</h3>
      {a.rows.length === 0 ? (
        <Empty>{t("لا توجد مبالغ مستحقة")}</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{isRec ? t("العميل") : t("المورد")}</th>
                {cols.map((c) => (
                  <th key={c} className="num">
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {a.rows.map((r) => (
                <tr key={r.party_id}>
                  <td>{r.name}</td>
                  {[r.opening, r.current, r.d31_60, r.d61_90, r.d90_plus, r.total].map((v, i) => (
                    <td key={i} className="num" style={i === 4 && Number(v) > 0 ? { color: "var(--danger, #b42318)", fontWeight: 600 } : undefined}>
                      {Number(v) ? money(v) : "—"}
                    </td>
                  ))}
                </tr>
              ))}
              <tr>
                <td>
                  <b>{t("الإجمالي")}</b>
                </td>
                {sum.map((v, i) => (
                  <td key={i} className="num">
                    <b>{money(v)}</b>
                  </td>
                ))}
              </tr>
            </tbody>
          </table>
        </div>
      )}
      <p className="muted" style={{ marginBottom: 0, fontSize: 12 }}>{t("العمر = الأيام منذ تأكيد الفاتورة. تُسدَّد الأقدم أولاً، والأرصدة الدائنة لا تُحتسب.")}</p>
    </div>
  );
}
