/** تفكيك انحرافات تكلفة الأمر — انحراف الاستخدام والسعر لكل مكوّن مقابل القياسي (مقسّم من ProductionOrders.tsx). */
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { useFetch } from "../../hooks";
import { money, num } from "../../format";
import { Alert, Empty, Loading } from "../../ui";

/** تفكيك انحرافات تكلفة الأمر: انحراف الاستخدام (كمية) والسعر (تكلفة) لكل مكوّن —
 * مجموعهما = فعلي − قياسي (هوية محاسبية) + الاستهلاك خارج القائمة والمصروفات. */
export function VariancesPanel({ orderId }: { orderId: number }) {
  const { t } = useI18n();
  const v = useFetch(() => api.get<any>(`/production-orders/${orderId}/variances`), `po-variances-${orderId}`);
  if (v.loading) return <Loading />;
  if (v.error) return <Alert kind="error">{v.error}</Alert>;
  const d = v.data;
  if (!d) return null;
  const lines: any[] = d.lines ?? [];
  return (
    <div className="card card-pad" style={{ marginTop: 4 }}>
      <div style={{ display: "flex", gap: 18, flexWrap: "wrap", marginBottom: 8, fontSize: 13 }}>
        <span>{t("إجمالي قياسي: ")}<b className="num">{money(d.std_total)}</b></span>
        <span>{t("إجمالي فعلي: ")}<b className="num">{money(d.actual_total)}</b></span>
        <span style={{ color: Number(d.actual_total) - Number(d.std_total) > 0 ? "var(--danger,#b3261e)" : "var(--ok-fg,#1b5e20)" }}>
          {t("الفرق: ")}<b className="num">{money(Number(d.actual_total) - Number(d.std_total))}</b>
        </span>
        {Number(d.unplanned_value) > 0 && <span>{t("خارج القائمة: ")}<b className="num">{money(d.unplanned_value)}</b></span>}
        {Number(d.costs_spend) > 0 && <span>{t("أجور/أعباء: ")}<b className="num">{money(d.costs_spend)}</b></span>}
      </div>
      {lines.length > 0 ? (
        <div className="table-wrap">
          <table style={{ fontSize: 12.5 }}>
            <thead>
              <tr>
                <th>{t("المكوّن")}</th>
                <th className="num">{t("الكمية القياسية")}</th>
                <th className="num">{t("الفعلي")}</th>
                <th className="num" title={t("(فعلي − قياسي) × التكلفة القياسية")}>{t("انحراف الاستخدام")}</th>
                <th className="num" title={t("فعلي × (الفعلي − القياسي)")}>{t("انحراف السعر")}</th>
                <th className="num">{t("الإجمالي")}</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((l, i) => (
                <tr key={i}>
                  <td>{l.name ?? `#${l.component_id}`}</td>
                  <td className="num">{num(l.std_qty)}</td>
                  <td className="num">{num(l.actual_qty)}</td>
                  <td className="num" style={{ color: Number(l.usage_variance) > 0 ? "var(--danger,#b3261e)" : undefined }}>{money(l.usage_variance)}</td>
                  <td className="num" style={{ color: Number(l.price_variance) > 0 ? "var(--danger,#b3261e)" : undefined }}>{money(l.price_variance)}</td>
                  <td className="num"><b>{money(l.total_variance)}</b></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Empty>{t("لا بنود قياسية — الأمر بلا لقطة تكلفة معيارية.")}</Empty>}
    </div>
  );
}
