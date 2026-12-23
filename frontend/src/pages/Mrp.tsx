import { useState } from "react";
import { escapeHtml } from "../html";
import { api } from "../api";
import { useI18n } from "../i18n";
import { num } from "../format";
import type { MrpReport, MrpRow } from "../types";
import { Alert, Empty, Loading, PageHeader } from "../ui";

function transfers(row: MrpRow) {
  return row.transfers?.map(x => x.warehouse_name + " · " + num(x.quantity)).join("، ") || "—";
}

function MrpKpi({ label, value, warn }: { label: string; value: string; warn?: boolean }) {
  return (
    <div className={`card kpi${warn ? " warn" : ""}`} aria-label={label}>
      <div className="kpi-body">
        <div className="label">{label}</div>
        <div className="value">{value}</div>
      </div>
    </div>
  );
}

/** تخطيط احتياجات المواد: أساس الطلب معلن وقابل للاختيار (مؤكدة / مسودات / كل المفتوح) − المتاح → تفجير BOM → مقترحات. */
export default function Mrp() {
  const { t } = useI18n();
  const [drafts, setDrafts] = useState(false);
  const [site, setSite] = useState("");
  const [includeSafety, setIncludeSafety] = useState(false);
  const [demandBasis, setDemandBasis] = useState<"confirmed" | "draft" | "all">("confirmed");
  const [report, setReport] = useState<MrpReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [printing, setPrinting] = useState(false);

  const [action, setAction] = useState("all");
  const [search, setSearch] = useState("");
  const query = search.trim().toLowerCase();
  const sites = new Map((report?.rows ?? []).map(r => [String(r.warehouse_id),r.warehouse_name]));
  const visible = (report?.rows ?? []).filter(row =>
    (!site || String(row.warehouse_id) === site) &&
    (action === "all" || row.action === action || (action === "transfer" && row.transfers?.length)) &&
    [row.name, row.sku, row.supplier_name].some(value => (value ?? "").toLowerCase().includes(query))
  );
  const basis = demandBasis === "confirmed" ? t("مؤكدة غير مسلّمة")
    : demandBasis === "draft" ? t("أوامر بيع مسودات") : t("كل الطلب المفتوح");
  const selection = action === "transfer" ? t("تحويل") : action === "purchase" ? t("شراء") : action === "produce" ? t("تصنيع") : t("الكل");

  const load = async () => {
    setReport(null);
    setAction("all");
    setSearch("");
    setSite("");
    setLoading(true);
    setError(null);
    try {
      setReport(await api.get<MrpReport>(`/mrp?include_safety=${includeSafety}&demand=${demandBasis}&include_draft_purchases=${drafts}`));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const printReport = () => {
    if (!report) return;
    setPrinting(true);
    try {
      const f = document.createElement("iframe"); f.style.cssText = "position:fixed;right:0;bottom:0;border:0;width:0;height:0;"; document.body.appendChild(f); const w = f.contentWindow;
      if (!w) { f.remove(); return; }
      const title = t("تخطيط احتياجات المواد (MRP)");
      w.document.write(`<!doctype html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>${title}</title>
        <style>
          @page { size: A4 landscape; margin: 8mm; } body { font-family: Tahoma, Arial, sans-serif; padding: 16px; }
          h1 { text-align: center; font-size: 20px; }
          h2 { text-align: center; font-weight: normal; font-size: 13px; color: #444; }
          h3 { font-size: 14px; margin: 16px 0 6px; }
          table { width: 100%; border-collapse: collapse; margin-top: 6px; }
          th, td { border: 1px solid #999; padding: 5px 8px; text-align: center; font-size: 10px; overflow-wrap: anywhere; }
          th { background: #eee; }
        </style></head><body>
        <h1>${title}</h1>
        <h2>${t("تاريخ التوليد")}: ${new Date(report.generated_at).toLocaleString("ar-EG")} · ${report.include_safety ? t("مع احتساب الأمان") : t("بدون احتساب الأمان")}</h2>
        <h2>${t("أساس الطلب")} · ${basis} · ${drafts ? "مع خصم مسودات الشراء" : "دون خصم مسودات الشراء"} · ${escapeHtml(sites.get(site) ?? "كل المخازن")}</h2>
        <p>الوارد المتبقي من الاستلام الجزئي والتحويلات المقترحة تقديرات تخطيطية. راجع موعد الوصول قبل التنفيذ.</p>
        <h3>${t("ملخص كامل قبل التصفية")}</h3>
        <table><tbody>
          <tr><th>${t("أصناف بنقص مباشر")}</th><td>${num(report.summary.direct_shortages)}</td></tr>
          <tr><th>${t("مكونات ناقصة")}</th><td>${num(report.summary.component_shortages)}</td></tr>
          <tr><th>${t("أوامر إنتاج مقترحة")}</th><td>${num(report.summary.produce_count)}</td></tr>
          <tr><th>${t("أوامر شراء مقترحة")}</th><td>${num(report.summary.purchase_count)}</td></tr>
        </tbody></table>
        <h3>${t("التفاصيل")} · ${selection} · ${escapeHtml(search)} (${visible.length})</h3>
        <table><thead><tr>
          <th>${t("الصنف")}</th><th>${t("المستوى")}</th><th>${t("المطلوب")}</th><th>المخزن</th><th>المتاح المحلي</th><th>رصيد الشركة</th><th>العجز المحلي</th><th>وارد جزئي متبقٍ</th><th>مسودات شراء</th><th>الوارد المحتسب</th><th>تحويل من</th><th>صافي العجز</th><th>${t("الإجراء المقترح")}</th><th>${t("المورد")}</th>
        </tr></thead>
        <tbody>${visible.map((r) => `<tr>
          <td>${escapeHtml(r.name)} <span dir="ltr">(${escapeHtml(r.sku)})</span></td>
          <td>${r.level === 0 ? t("مباشر") : r.level}</td>
          <td>${num(r.gross)}</td><td>${escapeHtml(r.warehouse_name)}</td><td>${num(r.on_hand)}</td>
          <td>${num(r.company_stock ?? 0)}</td><td>${num(r.local_shortage ?? r.net)}</td>
          <td>${num(r.incoming ?? 0)}</td><td>${num(r.draft_purchases ?? 0)}</td><td>${num(r.incoming_used ?? 0)}</td>
          <td>${escapeHtml(transfers(r))}</td><td>${num(r.net)}</td>
          <td>${r.action === "produce" ? t("أمر إنتاج مقترح") + " — " + num(r.suggested_qty) : r.action === "purchase" ? t("أمر شراء مقترح") + " — " + num(r.suggested_qty) : "—"}</td>
          <td>${escapeHtml(r.supplier_name ?? "—")}</td>
        </tr>`).join("") || `<tr><td colspan="14">—</td></tr>`}</tbody></table>
        </body></html>`);
      w.document.close(); w.focus(); setTimeout(() => { try { w.print(); } catch { /* ignore */ } }, 400); w.addEventListener("afterprint", () => setTimeout(() => f.remove(), 500)); setTimeout(() => f.remove(), 120000);
    } finally {
      setPrinting(false);
    }
  };

  return (
    <>
      <PageHeader title={t("تخطيط احتياجات المواد (MRP)")}>
        <button className="btn-print pill-lg" disabled={printing || !report} onClick={printReport}>
          {printing ? t("… جارٍ التجهيز") : t("طباعة")}
        </button>
      </PageHeader>
      <div className="mrp-toolbar">
        <div className="mrp-demand-head">
          <div>
            <span className="mrp-section-label">{t("أساس الطلب")}</span>
            <p>{t("الطلب حسب الأساس المختار − المتاح، مع تفجير قوائم المواد متعدد المستويات.")}</p>
          </div>
          <label className="check mrp-safety">
            <input type="checkbox" disabled={loading} checked={includeSafety} onChange={(e) => { setReport(null); setIncludeSafety(e.target.checked); }} />
            <span>{t("احتساب حد إعادة الطلب كأمان إضافي")}</span>
          </label>
        </div>
        <label className="check">
          <input type="checkbox" disabled={loading} checked={drafts} onChange={e=>{setReport(null);setDrafts(e.target.checked);}} />
          خصم مسودات الشراء من الاحتياج المتوقع
        </label>
        <div className="mrp-demand-options" role="radiogroup" aria-label={t("أساس الطلب")}>
          {([
            ["confirmed", t("مؤكدة غير مسلّمة"), t("الافتراضي")],
            ["draft", t("أوامر بيع مسودات"), ""],
            ["all", t("كل الطلب المفتوح"), ""],
          ] as const).map(([key, label, suffix]) => (
            <button
              key={key}
              type="button"
              role="radio"
              aria-checked={demandBasis === key}
              className={demandBasis === key ? "active" : ""}
              disabled={loading}
              onClick={() => { if (key !== demandBasis) setReport(null); setDemandBasis(key); }}
            >
              <span>{label}</span>
              {suffix && <small>{suffix}</small>}
            </button>
          ))}
        </div>
        <div className="mrp-toolbar-actions">
          <button className="btn btn-primary" disabled={loading} onClick={() => void load()}>
            {loading ? t("… جارٍ الحساب") : t("احسب الاحتياجات")}
          </button>
          {report && (
            <span className="mrp-generated">
              {t("آخر حساب")}: {new Date(report.generated_at).toLocaleString("ar-EG")}
            </span>
          )}
        </div>
      </div>
      <Alert>{error}</Alert>
      {loading && !report ? (
        <Loading />
      ) : report ? (
        <>
          <div className="kpis">
            <MrpKpi label={t("أصناف بنقص مباشر")} value={num(report.summary.direct_shortages)} warn={report.summary.direct_shortages > 0} />
            <MrpKpi label={t("مكونات ناقصة")} value={num(report.summary.component_shortages)} warn={report.summary.component_shortages > 0} />
            <MrpKpi label={t("أوامر إنتاج مقترحة")} value={num(report.summary.produce_count)} />
            <MrpKpi label={t("أوامر شراء مقترحة")} value={num(report.summary.purchase_count)} />
          </div>
          <div className="card card-pad" style={{display:"flex",flexWrap:"wrap",gap:12,alignItems:"center"}}>
            <label>مخزن الصرف <select value={site} onChange={e=>setSite(e.target.value)}>
              <option value="">كل المخازن</option>
              {Array.from(sites, ([id,name])=><option key={id} value={id}>{name}</option>)}
            </select></label>
            <label>{t("نوع المقترح")} <select value={action} onChange={e => setAction(e.target.value)}>
              <option value="all">{t("الكل")}</option>
              <option value="transfer">تحويل</option>
              <option value="purchase">{t("شراء")}</option>
              <option value="produce">{t("تصنيع")}</option>
            </select></label>
            <label>{t("بحث بالصنف أو الكود أو المورد")} <input type="search" value={search} onChange={e => setSearch(e.target.value)} /></label>
            <span>{t("الصفوف المعروضة")} {visible.length} / {report.rows.length}</span>
            <button className="btn" onClick={() => { setSite(""); setSearch(""); setAction("all"); }}>{t("مسح التصفية")}</button>
          </div>
          <p className="muted">صافي العجز بعد خصم الوارد المتبقي من أوامر الشراء المستلمة جزئيًا والتحويلات المقترحة. راجع موعد الوصول قبل التنفيذ. رصيد الشركة والوارد لكل مخزن يتكرران عند تعدد المستويات، ويُخصم الوارد المحتسب مرة واحدة فقط.</p>
          <div className="card table-wrap mrp-table-card">
            <table className="mrp-table">
              <thead>
                <tr>
                  <th>{t("الصنف")}</th>
                  <th className="num">{t("المستوى")}</th>
                  <th className="num">{t("المطلوب")}</th>
                  <th>مخزن الصرف</th><th>المتاح المحلي</th><th>رصيد الشركة</th><th>العجز المحلي</th>
                  <th>وارد جزئي متبقٍ</th><th>مسودات شراء</th><th>الوارد المحتسب</th><th>تحويل مقترح من</th>
                  <th>صافي العجز</th>
                  <th>{t("الإجراء المقترح")}</th>
                  <th>{t("المورد")}</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((r) => (
                  <tr key={`${r.warehouse_id}-${r.product_id}-${r.level}`} className={r.net > 0 ? "mrp-row-shortage" : undefined}>
                    <td>
                      {r.name} <span className="muted" dir="ltr">({r.sku})</span>
                    </td>
                    <td className="num">{r.level === 0 ? t("مباشر") : r.level}</td>
                    <td className="num">{num(r.gross)}</td>
                    <td>{r.warehouse_name}</td><td className="num">{num(r.on_hand)}</td>
                    <td>{num(r.company_stock ?? 0)}</td><td>{num(r.local_shortage ?? r.net)}</td>
                    <td>{num(r.incoming ?? 0)}</td><td>{num(r.draft_purchases ?? 0)}</td>
                    <td>{num(r.incoming_used ?? 0)}</td><td>{transfers(r)}</td>
                    <td className="num" style={{ fontWeight: r.net > 0 ? 700 : 400 }}>{num(r.net)}</td>
                    <td>
                      {r.action === "produce" ? (
                        <span className="badge badge-ok">{t("أمر إنتاج مقترح")} · {num(r.suggested_qty)}</span>
                      ) : r.action === "purchase" ? (
                        <span className="badge badge-warn">{t("أمر شراء مقترح")} · {num(r.suggested_qty)}</span>
                      ) : r.action === "transfer" ? <span>تحويل داخلي</span> : (
                        <span className="muted">—</span>
                      )}
                    </td>
                    <td>{r.supplier_name ?? "—"}</td>
                  </tr>
                ))}
                {visible.length === 0 && report.rows.length > 0 && (
                  <tr><td colSpan={14}>{t("لا توجد نتائج مطابقة للتصفية")}</td></tr>
                )}
                {report.rows.length === 0 && (
                  <tr><td colSpan={14}><Empty>{t("لا نقص — كل الاحتياجات مغطاة من المتاح الحالي ✅")}</Empty></td></tr>
                )}
              </tbody>
            </table>
          </div>
        </>
      ) : (
        <Empty>{t("اضغط «احسب الاحتياجات» لبدء التخطيط")}</Empty>
      )}
    </>
  );
}
