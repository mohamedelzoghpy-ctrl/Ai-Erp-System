/** تفاصيل الفاتورة — الطباعة والتنزيل والتحويل والاستلام الجزئي والمرتجع والحجز (مقسّم من Orders.tsx). */
import { useState } from "react";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { dateTime, money, num } from "../../format";
import { useAction } from "../../hooks";
import { useAuth } from "../../auth";
import type { Order } from "../../types";
import { Alert, Field, Modal, PaymentBadge, StatusBadge } from "../../ui";
import { ReturnDialog } from "../Returns";
import { sendInvoiceWhatsApp, type KindConfig } from "./shared";
import { PartialReceiveDialog } from "./PartialReceiveDialog";

// -------------------------------------------------------------- order detail
// PDF printing is shared: api.printPdf(path) sends the document to the browser print dialog.

export function OrderDetail({
  cfg,
  order,
  partyName,
  warehouseName,
  onClose,
  onChanged,
}: {
  cfg: KindConfig;
  order: Order;
  partyName: string;
  warehouseName: string;
  onClose: () => void;
  onChanged: () => void;
}) {
  const { busy, error, run } = useAction();
  const { can } = useAuth();
  const { t } = useI18n();
  const isDraft = order.status === "draft";
  const isSales = cfg.partyField === "customer_id";
  const [returning, setReturning] = useState(false);
  const [receiving, setReceiving] = useState(false);

  const transition = (path: string, confirmText: string) => {
    if (!confirm(confirmText)) return;
    void run(async () => {
      await api.post(`${cfg.path}/${order.id}/${path}`);
      onChanged();
    });
  };

  // تفكيك الإجمالي كما يُخزَّن عند الإنشاء: الصافي = الإجمالي − الخصم + الضريبة
  const discountAmt = Number(order.discount_amount ?? 0);
  const taxAmt = Number(order.tax_amount ?? 0);
  const gross = Number(order.total_amount) + discountAmt - taxAmt;

  return (
    <Modal title={`${cfg.orderWord} #${order.id}`} onClose={onClose} fullscreen>
      <Alert>{error}</Alert>
      <div className="purchase-order-editor">
        <section className="quotation-editor" aria-label={t("بيانات الفاتورة")}>
          <header className="quotation-editor-head">
            <h2>{cfg.orderWord} #{order.id}</h2>
            <div>{cfg.partyField === "customer_id" ? t("رقم المسودة") : t("رقم الفاتورة")}: <strong>#{order.id}</strong></div>
            <div>{t("التاريخ: ")}<strong>{dateTime(order.created_at)}</strong></div>
          </header>
          <div className="quotation-editor-meta pos-document-meta">
            <div className="quotation-meta-column">
              <Field label={cfg.partyLabel}>
                <input readOnly value={partyName} />
              </Field>
              <Field label={t("اسم المخزن")}>
                <input readOnly value={warehouseName} />
              </Field>
              {order.safe_name !== undefined && order.safe_name !== null && (
                <Field label={t("اسم الخزينة")}>
                  <input readOnly value={order.safe_name} />
                </Field>
              )}
            </div>
            <div className="quotation-meta-column">
              <Field label={t("الحالة")}>
                <div style={{ minHeight: 38, display: "flex", alignItems: "center", gap: 6 }}>
                  <StatusBadge status={order.status} />
                  {order.reserved && <span className="badge badge-warn">🔒 {t("محجوز")}</span>}
                </div>
              </Field>
              {order.payment_status && (
                <Field label={t("السداد")}>
                  <div style={{ minHeight: 38, display: "flex", alignItems: "center" }}>
                    <PaymentBadge status={order.payment_status} />
                  </div>
                </Field>
              )}
              {order.rep_name !== undefined && (
                <Field label={t("مندوب المبيعات")}>
                  <input readOnly value={order.rep_name ?? "—"} />
                </Field>
              )}
            </div>
          </div>
        </section>

        <div className="card card-pad pos-items-card purchase-order-items">
          <table className="lines">
            <thead>
              <tr>
                <th>{t("المنتج")}</th>
                <th style={{ width: 90 }} className="num">{t("الكمية")}</th>
                {!isSales && <th style={{ width: 130 }} className="num">{t("المُستلم")}</th>}
                <th style={{ width: 130 }} className="num">{cfg.priceLabel}</th>
                <th className="num">{t("الإجمالي")}</th>
              </tr>
            </thead>
            <tbody>
              {order.items.map((it) => {
                const price = it[cfg.priceField] ?? "0";
                return (
                  <tr key={it.id}>
                    <td>{it.product_name ?? `#${it.product_id}`}</td>
                    <td className="num">{num(it.quantity)}</td>
                    {!isSales && (
                      <td className="num" style={{ fontWeight: (it.received_quantity ?? 0) > 0 ? 700 : 400 }}>
                        {num(it.received_quantity ?? 0)}
                      </td>
                    )}
                    <td className="num">{money(price)}</td>
                    <td className="num">{money(Number(price) * it.quantity)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        <section className="card card-pad pos-summary-card purchase-order-summary">
          <div className="purchase-cost-breakdown">
            <div className="pos-summary-total">
              <span className="label">{t("إجمالي الأصناف")}</span>
              <strong>{money(gross)}</strong>
            </div>
            {discountAmt > 0 && (
              <div className="pos-summary-total">
                <span className="label">{t("الخصم")}</span>
                <strong>{money(order.discount_amount)}</strong>
              </div>
            )}
            {taxAmt > 0 && (
              <div className="pos-summary-total">
                <span className="label">{t("ضريبة القيمة المضافة")}</span>
                <strong>{money(order.tax_amount)}</strong>
              </div>
            )}
            <div className="pos-summary-total pos-summary-net">
              <span className="label">{t("صافي قيمة الفاتورة")}</span>
              <strong>{money(order.total_amount)}</strong>
            </div>
          </div>
          {order.payment_status && (
            <p style={{ margin: "12px auto 0", textAlign: "center" }}>
              {t("السداد: ")}<PaymentBadge status={order.payment_status} /> · {t("المسدد: ")}<b>{money(order.paid_amount)}</b> · {t("المتبقي: ")}<b>{money(order.balance_due)}</b>
              <span className="muted" style={{ display: "block", fontSize: 12 }}>
                {t("تُوزَّع المدفوعات تلقائياً على الأقدم أولاً (رصيد أول المدة ثم الفواتير بترتيب تأكيدها).")}
              </span>
            </p>
          )}
          {order.notes && (
            <Field label={t("ملاحظات")}>
              <textarea readOnly rows={2} value={order.notes} />
            </Field>
          )}
        </section>
      </div>

      <div className="form-actions" style={{ marginBottom: 4 }}>
        <button className="btn-print pill-lg" disabled={busy} onClick={() => void run(() => api.printPdf(`${cfg.path}/${order.id}/pdf`))}>
          {t("طباعة")}
        </button>
        {isSales && (
          <button className="btn" disabled={busy} title={t("إرسال الفاتورة للعميل على واتساب")}
            onClick={() => void sendInvoiceWhatsApp(cfg, order.id, partyName)}>
            💬 واتساب
          </button>
        )}
        <button className="btn" disabled={busy} onClick={() => void run(() => api.download(`${cfg.path}/${order.id}/pdf`, `${cfg.docPrefix}-${order.id}.pdf`))}>
          {t("⬇ تنزيل PDF")}
        </button>
        <button className="btn" disabled={busy} onClick={() => void run(() => api.download(`${cfg.path}/${order.id}/xlsx`, `${cfg.docPrefix}-${order.id}.xlsx`))}>
          {t("⬇ تنزيل Excel")}
        </button>
      </div>

      {isDraft ? (
        <div className="form-actions">
          {isSales ? (
            <>
              {can(isSales ? "sales.order.confirm" : "purchasing.order.receive") && can(isSales ? "sales.order.post" : "purchasing.order.post") && <button
                className="btn btn-primary"
                disabled={busy}
                onClick={() => transition(cfg.commit.path, cfg.commit.confirmText)}
              >
                ✅ {cfg.commit.label}
              </button>}
              {order.reserved ? (
                <button
                  className="btn"
                  title={t("تحرير الحجز — تعود الكمية إلى «متاح للبيع»")}
                  disabled={busy}
                  onClick={() => void run(async () => {
                    await api.del(`/sales-orders/${order.id}/reserve`);
                    onChanged();
                  })}
                >
                  🔓 {t("تحرير الحجز")}
                </button>
              ) : (
                <button
                  className="btn btn-success"
                  title={t("حجز الكميات للمسودة — تُخصم من «متاح للبيع» حتى التأكيد أو التحرير")}
                  disabled={busy}
                  onClick={() => void run(async () => {
                    await api.post(`/sales-orders/${order.id}/reserve`, {});
                    onChanged();
                  })}
                >
                  🔒 {t("حجز المخزون")}
                </button>
              )}
              <button
                className="btn btn-success"
                title={t("نسخة رسمية من بيان الأسعار — بدون أي خصم من الأرصدة")}
                disabled={busy}
                onClick={() => void run(() => api.download(`${cfg.path}/${order.id}/quotation.pdf`, `quotation-SO-${order.id}.pdf`))}
              >
                {t("🧾 تحويل إلى بيان أسعار مبيعات")}
              </button>
              {can(isSales ? "sales.order.cancel" : "purchasing.order.cancel") && <button className="btn btn-danger" disabled={busy} onClick={() => transition("cancel", `${t("إلغاء ")}${cfg.orderWord}${t("؟ لا يمكن التراجع.")}`)}>
                {t("إلغاء ")}{cfg.orderWord}
              </button>}
            </>
          ) : (
            <>
              <button className="btn btn-primary" disabled={busy} onClick={() => transition(cfg.commit.path, cfg.commit.confirmText)}>
                {cfg.commit.label}
              </button>
              {can("purchasing.order.receive") && <button className="btn btn-success" disabled={busy} onClick={() => setReceiving(true)}>
                📦 {t("استلام جزئي")}
              </button>}
              <button className="btn btn-danger" disabled={busy} onClick={() => transition("cancel", `${t("إلغاء ")}${cfg.orderWord}${t("؟ لا يمكن التراجع.")}`)}>
                {t("إلغاء ")}{cfg.orderWord}
              </button>
            </>
          )}
        </div>
      ) : (
        <>
          <p className="muted" style={{ marginBottom: 8 }}>
            {order.status === "cancelled" ? `${cfg.orderWord}${t(" ملغاة.")}` : isSales ? t("تم تحويل المسودة إلى فاتورة مبيعات وخصم الكميات من الأرصدة.") : `${t("تم تنفيذ ")}${cfg.orderWord}${t(" وتحديث المخزون.")}`}
          </p>
          {order.status === "partial" && !isSales && (
            <div className="form-actions">
              <button className="btn btn-primary" disabled={busy} onClick={() => setReceiving(true)}>
                📦 {t("استلام جزئي")}
              </button>
            </div>
          )}
          {order.status === cfg.doneStatus && order.items.some((i) => i.quantity > (i.returned_quantity ?? 0)) && (
            <div className="form-actions">
              <button className="btn" onClick={() => setReturning(true)}>
                {t("↩ تسجيل ")}{cfg.returnWord}
              </button>
            </div>
          )}
        </>
      )}
      {receiving && (
        <PartialReceiveDialog
          order={order}
          onClose={() => setReceiving(false)}
          onDone={() => {
            setReceiving(false);
            onChanged();
          }}
        />
      )}
      {returning && (
        <ReturnDialog
          cfg={cfg}
          order={order}
          onClose={() => setReturning(false)}
          onDone={() => {
            setReturning(false);
            onChanged();
          }}
        />
      )}
    </Modal>
  );
}
