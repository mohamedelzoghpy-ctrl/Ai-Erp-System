import { useState } from "react";
import { api } from "../api";
import { useI18n } from "../i18n";
import { num } from "../format";
import type { MrpReport } from "../types";
import { Alert, Empty, Loading, PageHeader } from "../ui";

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
  const [includeSafety, setIncludeSafety] = useState(false);
  const [demandBasis, setDemandBasis] = useState<"confirmed" | "draft" | "all">("confirmed");
  const [report, setReport] = useState<MrpReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [printing, setPrinting] = useState(false);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      setReport(await api.get<MrpReport>(`/mrp?include_safety=${includeSafety}&demand=${demandBasis}`));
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
      if (!w) return;
      const title = t("تخطيط احتياجات المواد (MRP)");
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
        <h2>${t("تاريخ التوليد")}: ${new Date(report.generated_at).toLocaleString("ar-EG")} · ${report.include_safety ? t("مع احتساب الأمان") : t("بدون احتساب الأمان")}</h2>
        <h3>${t("الملخص")}</h3>
        <table><tbody>
          <tr><th>${t("أصناف بنقص مباشر")}</th><td>${num(report.summary.direct_shortages)}</td></tr>
          <tr><th>${t("مكونات ناقصة")}</th><td>${num(report.summary.component_shortages)}</td></tr>
          <tr><th>${t("أوامر إنتاج مقترحة")}</th><td>${num(report.summary.produce_count)}</td></tr>
          <tr><th>${t("أوامر شراء مقترحة")}</th><td>${num(report.summary.purchase_count)}</td></tr>
        </tbody></table>
        <h3>${t("التفاصيل")}</h3>
        <table><thead><tr>
          <th>${t("الصنف")}</th><th>${t("المستوى")}</th><th>${t("المطلوب")}</th><th>${t("المتاح")}</th><th>${t("النقص")}</th><th>${t("الإجراء المقترح")}</th><th>${t("المورد")}</th>
        </tr></thead>
        <tbody>${report.rows.map((r) => `<tr>
          <td>${r.name} <span dir="ltr">(${r.sku})</span></td>
          <td>${r.level === 0 ? t("مباشر") : r.level}</td>
          <td>${num(r.gross)}</td><td>${num(r.on_hand)}</td><td>${num(r.net)}</td>
          <td>${r.action === "produce" ? t("أمر إنتاج مقترح") + " — " + num(r.suggested_qty) : r.action === "purchase" ? t("أمر شراء مقترح") + " — " + num(r.suggested_qty) : "—"}</td>
          <td>${r.supplier_name ?? "—"}</td>
        </tr>`).join("") || `<tr><td colspan="7">—</td></tr>`}</tbody></table>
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
            <input type="checkbox" checked={includeSafety} onChange={(e) => setIncludeSafety(e.target.checked)} />
            <span>{t("احتساب حد إعادة الطلب كأمان إضافي")}</span>
          </label>
        </div>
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
              onClick={() => setDemandBasis(key)}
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
          <div className="card table-wrap mrp-table-card">
            <table className="mrp-table">
              <thead>
                <tr>
                  <th>{t("الصنف")}</th>
                  <th className="num">{t("المستوى")}</th>
                  <th className="num">{t("المطلوب")}</th>
                  <th className="num">{t("المتاح")}</th>
                  <th className="num">{t("النقص")}</th>
                  <th>{t("الإجراء المقترح")}</th>
                  <th>{t("المورد")}</th>
                </tr>
              </thead>
              <tbody>
                {report.rows.map((r) => (
                  <tr key={`${r.product_id}-${r.level}`} className={r.net > 0 ? "mrp-row-shortage" : undefined}>
                    <td>
                      {r.name} <span className="muted" dir="ltr">({r.sku})</span>
                    </td>
                    <td className="num">{r.level === 0 ? t("مباشر") : r.level}</td>
                    <td className="num">{num(r.gross)}</td>
                    <td className="num">{num(r.on_hand)}</td>
                    <td className="num" style={{ fontWeight: r.net > 0 ? 700 : 400 }}>{num(r.net)}</td>
                    <td>
                      {r.action === "produce" ? (
                        <span className="badge badge-ok">{t("أمر إنتاج مقترح")} · {num(r.suggested_qty)}</span>
                      ) : r.action === "purchase" ? (
                        <span className="badge badge-warn">{t("أمر شراء مقترح")} · {num(r.suggested_qty)}</span>
                      ) : (
                        <span className="muted">—</span>
                      )}
                    </td>
                    <td>{r.supplier_name ?? "—"}</td>
                  </tr>
                ))}
                {report.rows.length === 0 && (
                  <tr><td colSpan={7}><Empty>{t("لا نقص — كل الاحتياجات مغطاة من المتاح الحالي ✅")}</Empty></td></tr>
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
