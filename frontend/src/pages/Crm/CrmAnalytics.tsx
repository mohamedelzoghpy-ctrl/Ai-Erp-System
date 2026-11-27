/** تحليلات CRM — قمع التحويل وأداء المصادر وأداء المندوبين والقادة الراكدين (مقسّم من Crm.tsx). */
import { useI18n } from "../../i18n";
import { money } from "../../format";
import { Empty } from "../../ui";
import type { Fetched } from "../../hooks";
import { SOURCE_LABELS, STAGES, STAGE_LABELS, dtLocal, type CrmFunnelOut, type CrmRepPerfRow, type CrmSourceRow, type CrmStaleRow, type Lead } from "./shared";

/** تحليلات CRM: قمع التحويل + أداء مصادر البيع + أداء المندوبين + القادة الراكدون. */
export function CrmAnalytics({ funnel, sources, repPerf, stale, boardLeads, onOpenActs }: {
  funnel: Fetched<CrmFunnelOut>;
  sources: Fetched<CrmSourceRow[]>;
  repPerf: Fetched<CrmRepPerfRow[]>;
  stale: Fetched<CrmStaleRow[]>;
  boardLeads: Lead[];
  onOpenActs: (l: Lead) => void;
}) {
  const { t } = useI18n();
  if (!funnel.data) return null;
  return (
    <div className="card card-pad">
      <h3 style={{ margin: "0 0 12px", fontSize: 15 }}>📊 {t("قمع التحويل")}</h3>
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginBottom: 16 }}>
        <div className="card card-pad" style={{ flex: 1, minWidth: 140 }}>
          <div className="muted" style={{ fontSize: 12 }}>{t("Pipeline المفتوح")}</div>
          <div style={{ fontWeight: 800, fontSize: 18 }}>{money(funnel.data.open_pipeline_value)}</div>
        </div>
        <div className="card card-pad" style={{ flex: 1, minWidth: 140 }}>
          <div className="muted" style={{ fontSize: 12 }}>{t("معدل الفوز")}</div>
          <div style={{ fontWeight: 800, fontSize: 18 }}>{funnel.data.win_rate_pct != null ? `${funnel.data.win_rate_pct}%` : "—"}</div>
        </div>
        <div className="card card-pad" style={{ flex: 1, minWidth: 140 }}>
          <div className="muted" style={{ fontSize: 12 }}>{t("متوسط الصفقة الفائزة")}</div>
          <div style={{ fontWeight: 800, fontSize: 18 }}>{funnel.data.avg_won_value ? money(funnel.data.avg_won_value) : "—"}</div>
        </div>
        <div className="card card-pad" style={{ flex: 1, minWidth: 140 }}>
          <div className="muted" style={{ fontSize: 12 }}>{t("عمر القائد حتى الفوز")}</div>
          <div style={{ fontWeight: 800, fontSize: 18 }}>{funnel.data.avg_days_to_win != null ? `${funnel.data.avg_days_to_win} ${t("يوم")}` : "—"}</div>
        </div>
      </div>
      {funnel.data.stages.map((s) => {
        const maxCount = Math.max(...funnel.data!.stages.map((x) => x.count), 1);
        const color = STAGES.find((x) => x.key === s.stage)?.bg ?? "#eaeef2";
        const textColor = STAGES.find((x) => x.key === s.stage)?.color ?? "#57606a";
        return (
          <div key={s.stage} style={{ marginBottom: 8 }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 13, marginBottom: 2 }}>
              <b style={{ color: textColor }}>{t((STAGE_LABELS as any)[s.stage])}</b>
              <span>{s.count} · {money(s.expected_value)}</span>
            </div>
            <div style={{ background: "#f0f3f7", borderRadius: 6, height: 14 }}>
              <div style={{ background: color, width: `${Math.max(4, (s.count / maxCount) * 100)}%`, height: "100%", borderRadius: 6 }} />
            </div>
          </div>
        );
      })}

      <h3 style={{ margin: "18px 0 8px", fontSize: 15 }}>🎯 {t("أداء مصادر البيع")}</h3>
      <div className="table-wrap">
        <table>
          <thead><tr><th>{t("المصدر")}</th><th className="num">{t("القادة")}</th><th className="num">{t("فاز")}</th><th className="num">{t("فقد")}</th><th className="num">{t("مفتوح")}</th><th className="num">{t("قيمة الفوز")}</th><th className="num">{t("معدل الفوز")}</th></tr></thead>
          <tbody>
            {(sources.data ?? []).map((s) => (
              <tr key={s.source}>
                <td>{t(SOURCE_LABELS[s.source] ?? s.source)}</td>
                <td className="num">{s.count}</td>
                <td className="num" style={{ color: "#15803d", fontWeight: 700 }}>{s.won_count}</td>
                <td className="num" style={{ color: "#b42318" }}>{s.lost_count}</td>
                <td className="num">{s.open_count}</td>
                <td className="num">{money(s.won_value)}</td>
                <td className="num">{s.win_rate_pct != null ? `${s.win_rate_pct}%` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3 style={{ margin: "18px 0 8px", fontSize: 15 }}>🏆 {t("أداء المندوبين في CRM")}</h3>
      <div className="table-wrap">
        <table>
          <thead><tr><th>{t("المندوب")}</th><th className="num">{t("Pipeline المفتوح")}</th><th className="num">{t("خطوط مفتوحة")}</th><th className="num">{t("فاز")}</th><th className="num">{t("قيمة الفوز")}</th><th className="num">{t("فقد")}</th><th className="num">{t("معدل الفوز")}</th></tr></thead>
          <tbody>
            {(repPerf.data ?? []).map((r, i) => (
              <tr key={i}>
                <td>{r.rep_name ?? t("بلا إسناد")}{i === 0 && Number(r.won_value ?? 0) > 0 ? " 🥇" : ""}</td>
                <td className="num">{money(r.open_pipeline_value)}</td>
                <td className="num">{r.open_leads}</td>
                <td className="num" style={{ color: "#15803d", fontWeight: 700 }}>{r.won_count}</td>
                <td className="num">{money(r.won_value)}</td>
                <td className="num" style={{ color: "#b42318" }}>{r.lost_count}</td>
                <td className="num">{r.win_rate_pct != null ? `${r.win_rate_pct}%` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3 style={{ margin: "18px 0 8px", fontSize: 15 }}>⏳ {t("قادة راكدون — بلا حركة 14 يومًا")}</h3>
      {(stale.data ?? []).length > 0 ? (
        <div className="table-wrap">
          <table>
            <thead><tr><th>{t("القائد")}</th><th>{t("النشاط")}</th><th>{t("المندوب")}</th><th className="num">{t("القيمة")}</th><th className="num">{t("آخر حركة")}</th><th className="num">{t("أيام الركود")}</th><th /></tr></thead>
            <tbody>
              {(stale.data ?? []).map((r) => (
                <tr key={r.id}>
                  <td>{r.name} <small className="muted" dir="ltr">{r.code}</small></td>
                  <td>{t((STAGE_LABELS as any)[r.status] ?? r.status)}</td>
                  <td>{r.rep_name ?? "—"}</td>
                  <td className="num">{money(r.expected_value)}</td>
                  <td>{dtLocal(r.last_activity_at)}</td>
                  <td className="num" style={{ fontWeight: r.stale_days > 30 ? 800 : 400, color: r.stale_days > 30 ? "#b42318" : "#9a6700" }}>{r.stale_days}</td>
                  <td className="actions">
                    <button className="btn btn-sm" onClick={() => {
                      const lead = boardLeads.find((x) => x.id === r.id) ?? { id: r.id };
                      onOpenActs(lead as Lead);
                    }}>📞 {t("تحريك")}</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Empty>{t("لا قادة راكدين — الفريق متحرك 👏")}</Empty>}
    </div>
  );
}
