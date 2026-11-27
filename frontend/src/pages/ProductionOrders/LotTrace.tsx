/** تتبع لوطات أمر التصنيع — الاستهلاك العكسي من الدفعة والتتبع الأمامي للسحب الاستدعائي (مقسّم من ProductionOrders.tsx). */
import { useState } from "react";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { useFetch } from "../../hooks";
import { num } from "../../format";
import type { ForwardTraceOut } from "../../types";
import { Alert, Empty, Loading, Modal } from "../../ui";

/** جدول اللوطات المستهلكة لأمر تصنيع — التتبع العكسي من الدفعة إلى الاستلام. */
export function LotTrace({ orderId }: { orderId: number }) {
  const { t } = useI18n();
  const [fwd, setFwd] = useState<{ lotId: number; lotCode: string } | null>(null);
  const lots = useFetch(() => api.get<{ component_name: string; lot_code: string; lot_id: number; qty: number; source: string; reference: string | null; expiry_date: string | null }[]>(`/production-orders/${orderId}/lots`), `po-lots-${orderId}`);
  if (lots.loading && !lots.data) return <Loading />;
  const rows = lots.data ?? [];
  if (rows.length === 0) return <small className="hint">{t("لا تخصيص لوطات — الصرف من مخزون غير مرتبط بلوطات")}</small>;
  return (
    <>
    {fwd && <ForwardTraceModal lotId={fwd.lotId} lotCode={fwd.lotCode} onClose={() => setFwd(null)} />}
    <div className="table-wrap" style={{ marginBottom: 4 }}>
      <table>
        <thead>
          <tr><th>{t("اللوط")}</th><th>{t("الصنف")}</th><th className="num">{t("الكمية")}</th><th>{t("المصدر")}</th><th>{t("المرجع")}</th><th>{t("انتهاء الصلاحية")}</th></tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <td><b dir="ltr">{r.lot_code}</b></td>
              <td>{r.component_name}</td>
              <td className="num">{num(r.qty)}</td>
              <td>{r.source === "purchase" ? t("استلام شراء") : r.source === "opening" ? t("افتتاحي") : t("يدوي")}</td>
              <td>{r.reference ?? "—"}</td>
              <td>{r.expiry_date ?? "—"}</td>
              <td className="actions">
                <button className="btn btn-sm" onClick={() => setFwd({ lotId: r.lot_id, lotCode: r.lot_code })}>
                  🔎 {t("تتبع أمامي")}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
    </>
  );
}

/** تتبع أمامي (سحب استدعاء): لوط خام ← الأوامر التي استهلكته ← دفعاته النهائية ورصيدها. */
export function ForwardTraceModal({ lotId, lotCode, onClose }: { lotId: number; lotCode: string; onClose: () => void }) {
  const { t } = useI18n();
  const tr = useFetch(() => api.get<ForwardTraceOut>(`/production-orders/lots/${lotId}/trace-forward`), `fwd-${lotId}`);
  return (
    <Modal title={`🔎 ${t("التتبع الأمامي — لوط ")}${lotCode}`} onClose={onClose} wide>
      <Alert>{tr.error}</Alert>
      {tr.loading && !tr.data ? <Loading /> : (
        <>
          <p className="muted" style={{ fontSize: 13, margin: "0 0 10px" }}>
            {t("اللوط الخام")} <b dir="ltr">{tr.data?.lot_code}</b>
            {tr.data?.product_name ? ` — ${tr.data.product_name}` : ""}
            {t(" — استُهلك في ")}{(tr.data?.orders ?? []).length}{t(" أمر تصنيع:")}
          </p>
          {(tr.data?.orders ?? []).length === 0 ? (
            <Empty>{t("لا توجد أوامر تصنيع استهلكت هذا اللوط.")}</Empty>
          ) : (tr.data?.orders ?? []).map((o) => (
            <div key={o.order_id} className="card card-pad" style={{ marginBottom: 10 }}>
              <div style={{ fontWeight: 800, marginBottom: 6 }}>
                {o.order_code} — {o.product_name} · {t("استهلك")} {num(o.consumed_qty)}
                <span className="badge badge-draft" style={{ marginInlineStart: 8 }}>{o.order_status}</span>
              </div>
              <table>
                <thead><tr><th>{t("الدفعة النهائية")}</th><th className="num">{t("كمية الدفعة")}</th><th>{t("الفحص")}</th><th className="num">{t("المتبقي بالمخازن")}</th></tr></thead>
                <tbody>
                  {o.batches.map((b, i) => (
                    <tr key={i}>
                      <td dir="ltr"><b>{b.batch_no}</b></td>
                      <td className="num">{num(b.qty)}</td>
                      <td>{b.qc_status === "passed" ? t("معتمدة") : b.qc_status === "rejected" ? t("مرفوضة") : t("قيد الفحص")}</td>
                      <td className="num" style={{ fontWeight: 700 }}>{num(b.finished_lot_qty)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        </>
      )}
    </Modal>
  );
}
