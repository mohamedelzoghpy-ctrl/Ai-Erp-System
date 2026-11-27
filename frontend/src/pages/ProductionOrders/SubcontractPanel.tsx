/** عهدة التصنيع الخارجي — تسليم واسترداد الخامات المصرَفة للمُصنّع (مقسّم من ProductionOrders.tsx). */
import { useState } from "react";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { useAction, useFetch } from "../../hooks";
import { num } from "../../format";
import type { SubCustodyRow } from "../../types";
import { Alert } from "../../ui";

/** عهدة التصنيع الخارجي: ما سُلّم للمُصنّع وما أُرجع — إرسال/استرداد خامات مصروفة. */
export function SubcontractPanel({ orderId, onChanged }: { orderId: number; onChanged: () => void }) {
  const { t } = useI18n();
  const custody = useFetch(() => api.get<SubCustodyRow[]>(`/production-orders/${orderId}/subcontract/custody`), `sub-custody-${orderId}`);
  const mats = useFetch(() => api.get<{ lines: { component_id: number; component_name?: string | null; required: string }[] }>(`/production-orders/${orderId}/materials-availability`), `sub-mats-${orderId}`);
  const { run, busy, error } = useAction();
  const [mode, setMode] = useState<"send" | "return">("send");
  const [productId, setProductId] = useState<number | "">("");
  const [qty, setQty] = useState("");

  const options = (mats.data?.lines ?? []).map((m) => ({ id: m.component_id, name: m.component_name ?? `#${m.component_id}`, issued: m.required }));

  const submit = () => {
    if (productId === "" || !qty || Number(qty) < 1) return;
    void run(async () => {
      await api.post(`/production-orders/${orderId}/subcontract/${mode}`, {
        lines: [{ product_id: productId, qty: Number(qty) }],
      });
      setQty("");
      custody.reload();
      onChanged();
    });
  };

  return (
    <div className="card card-pad" style={{ marginTop: 14 }}>
      <h4 style={{ margin: "0 0 8px" }}>🏭 {t("عهدة التصنيع الخارجي")}</h4>
      <Alert>{error}</Alert>
      {custody.data && custody.data.length > 0 ? (
        <div className="table-wrap" style={{ marginBottom: 10 }}>
          <table>
            <thead><tr><th>{t("الخامة")}</th><th className="num">{t("سُلّم")}</th><th className="num">{t("أُرجع")}</th><th className="num">{t("لدى المُصنّع")}</th></tr></thead>
            <tbody>
              {custody.data.map((r) => (
                <tr key={r.id}>
                  <td>{r.product_name}</td>
                  <td className="num">{num(r.qty_sent)}</td>
                  <td className="num">{num(r.qty_returned)}</td>
                  <td className="num" style={{ fontWeight: Number(r.outstanding) > 0 ? 800 : 400 }}>{num(r.outstanding)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <small className="hint" style={{ display: "block", marginBottom: 10 }}>{t("لا عهدة مسجلة — سجّل ما سلّمته للمُصنّع بعد صرف الخامات")}</small>
      )}
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "flex-end" }}>
        <select value={mode} onChange={(e) => setMode(e.target.value as "send" | "return")} style={{ width: 150 }}>
          <option value="send">{t("تسليم للمُصنّع")}</option>
          <option value="return">{t("استرداد عهدة")}</option>
        </select>
        <select value={productId} onChange={(e) => setProductId(e.target.value === "" ? "" : Number(e.target.value))} style={{ minWidth: 180 }}>
          <option value="">{t("اختر خامة مصروفة…")}</option>
          {options.map((p) => (
            <option key={p.id} value={p.id}>{p.name}</option>
          ))}
        </select>
        <input dir="ltr" type="number" min="1" step="0.001" style={{ width: 100 }} inputMode="decimal" placeholder={t("الكمية")} value={qty} onChange={(e) => setQty(e.target.value.replace(/[^0-9.]/g, ""))} />
        <button className="btn btn-primary btn-sm" disabled={busy || productId === "" || !qty || Number(qty) < 1} onClick={submit}>
          {busy ? t("…") : t("تسجيل")}
        </button>
      </div>
    </div>
  );
}
