import { useEffect, useState } from "react";
import { api } from "../api";
import { num } from "../format";
import { useAction, useFetch } from "../hooks";
import { useI18n } from "../i18n";
import type { ProductionOrder } from "../types";
import { Alert, Empty, Field, Loading, Modal, PageHeader } from "../ui";
import type { FormEvent } from "react";

/** نقطة التشغيل: للعاملين — أوامر قيد التنفيذ فقط، بدون أي أرقام مالية. */
export default function ProductionFloor() {
  const { t } = useI18n();
  const orders = useFetch(() => api.get<ProductionOrder[]>("/production-orders?status=in_progress&limit=1000"), "floor-orders");
  const [produceFor, setProduceFor] = useState<ProductionOrder | null>(null);
  const [produceQty, setProduceQty] = useState("");
  const [operatorName, setOperatorName] = useState(window.localStorage.getItem("mozad-floor-operator") ?? "");
  const [scanCode, setScanCode] = useState("");
  const [scanMsg, setScanMsg] = useState<string | null>(null);
  const act = useAction();

  // مسح باركود الدفعة: يفتح أمر الإنتاج المرتبط فوراً (شاشة لمسية للطابق)
  const doScan = async () => {
    const code = scanCode.trim();
    if (!code) return;
    setScanMsg(null);
    try {
      const tr = await api.get<any>(`/production-orders/batches/trace?batch_no=${encodeURIComponent(code)}`);
      const order = (orders.data ?? []).find((o) => o.id === tr.order_id);
      if (order) {
        setProduceFor(order);
        setScanCode("");
      } else {
        setScanMsg(`${t("الدفعة")} ${code} ${t("لأمر")} ${tr.order_code} — ${t("غير قيد التنفيذ الآن")}`);
      }
    } catch (err) {
      setScanMsg((err as Error).message);
    }
  };

  // تحديث دوري حتى يرى العامل الأوامر الجديدة بدون إعادة تحميل الصفحة
  useEffect(() => {
    const id = window.setInterval(() => orders.reload(), 30000);
    return () => window.clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const doProduce = (e: FormEvent) => {
    e.preventDefault();
    if (!produceFor) return;
    void act.run(async () => {
      await api.post(`/production-orders/${produceFor.id}/produce`, { qty: Number(produceQty), operator_name: operatorName.trim() || null });
      window.localStorage.setItem("mozad-floor-operator", operatorName.trim());
      setProduceFor(null);
      setProduceQty("");
      orders.reload();
    });
  };

  return (
    <>
      <PageHeader title={t("نقطة التشغيل")} />
      <Alert>{orders.error || act.error}</Alert>
      <div className="floor-scan-card">
        <div className="floor-scan-head">
          <span className="floor-scan-icon" aria-hidden="true">📷</span>
          <div>
            <b>{t("مسح باركود الدفعة")}</b>
            <small>{t("امسح أو اكتب رقم الدفعة ثم اضغط Enter")}</small>
          </div>
        </div>
        <div className="floor-scan-controls">
          <input
            dir="ltr"
            value={scanCode}
            onChange={(e) => setScanCode(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); void doScan(); } }}
            placeholder={t("امسح أو اكتب رقم الدفعة ثم Enter")}
          />
          <button className="floor-search-btn" onClick={() => void doScan()} disabled={!scanCode.trim()}>{t("بحث")}</button>
        </div>
        {scanMsg && <Alert>{scanMsg}</Alert>}
      </div>
      <div className="floor-order-summary">
        <span>{t("الأوامر قيد التنفيذ")}</span>
        <b>{orders.data?.length ?? 0}</b>
      </div>
      <div className="card table-wrap production-floor-table-card">
        {orders.loading && !orders.data ? (
          <Loading />
        ) : orders.data && orders.data.length > 0 ? (
          <table className="production-floor-table">
            <thead>
              <tr>
                <th>{t("الرقم")}</th>
                <th>{t("المنتج")}</th>
                <th>{t("المخطط")}</th>
                <th>{t("المنتج حتى الآن")}</th>
                <th>{t("الهالك")}</th>
                <th>{t("المتبقي")}</th>
                <th>{t("إجراءات")}</th>
              </tr>
            </thead>
            <tbody>
              {orders.data.map((o) => {
                const remaining = o.qty_planned - o.qty_produced - o.qty_scrapped;
                return (
                  <tr key={o.id}>
                    <td dir="ltr">{o.code}</td>
                    <td>{o.product_name ?? `#${o.product_id}`}</td>
                    <td className="num">{num(o.qty_planned)}</td>
                    <td className="num">{num(o.qty_produced)}</td>
                    <td className="num">{o.qty_scrapped ? num(o.qty_scrapped) : "—"}</td>
                    <td className="num">{num(remaining)}</td>
                    <td className="actions production-floor-action">
                      <button className="floor-record-produce" disabled={remaining <= 0} onClick={() => { setProduceFor(o); setProduceQty(String(remaining)); }}>
                        + {t("تسجيل إنتاج")}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : (
          <Empty>{t("لا توجد أوامر قيد التنفيذ حاليًا.")}</Empty>
        )}
      </div>

      {produceFor && (
        <Modal title={`${t("تسجيل إنتاج")} — ${produceFor.code}`} onClose={() => { setProduceFor(null); setProduceQty(""); }}>
          <form onSubmit={doProduce}>
            <Alert>{act.error}</Alert>
            <p className="muted" style={{ marginTop: 0, fontSize: 13 }}>
              {t("المنتج")}: <b>{produceFor.product_name}</b> · {t("المخطط")}: <b>{num(produceFor.qty_planned)}</b> · {t("المنتج حتى الآن")}: <b>{num(produceFor.qty_produced)}</b> · {t("المتبقي")}: <b>{num(produceFor.qty_planned - produceFor.qty_produced - produceFor.qty_scrapped)}</b>
            </p>
            <Field label={t("اسم المشغّل")} hint={t("يُحفظ على الجهاز للدفعات القادمة")}>
              <input value={operatorName} onChange={(e) => setOperatorName(e.target.value)} placeholder={t("اسم العامل على الخط")} />
            </Field>
            <Field label={t("كمية الدفعة المنتجة")}>
              <input type="number" min="1" max={produceFor.qty_planned - produceFor.qty_produced - produceFor.qty_scrapped} step="1" value={produceQty} onChange={(e) => setProduceQty(e.target.value)} required autoFocus />
            </Field>
            <div className="form-actions">
              <button type="submit" className="btn btn-primary" disabled={act.busy}>
                {act.busy ? t("جارٍ التسجيل…") : t("تسجيل الإنتاج")}
              </button>
              <button type="button" className="btn" onClick={() => { setProduceFor(null); setProduceQty(""); }}>
                {t("إلغاء")}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
