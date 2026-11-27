import type { StockDocument } from "./types";
import { useI18n } from "./i18n";
import { money, num } from "./format";
import { Alert, Modal } from "./ui";

export function StockDocumentPreview({
  document,
  title,
  canViewCost,
  onClose,
  onPrint,
}: {
  document: StockDocument;
  title: string;
  canViewCost: boolean;
  onClose: () => void;
  onPrint: () => void;
}) {
  const { t } = useI18n();
  const items = document.items?.length ? document.items : [{
    product_id: document.product_id,
    product_name: document.product_name,
    sku: document.sku,
    quantity: document.quantity,
    unit_cost: document.unit_cost,
    total_cost: document.total_cost,
    serials: [],
  }];
  return (
    <Modal title={`${t("معاينة الإذن")} ${document.reference}`} onClose={onClose} wide>
      <div className="card card-pad">
        <div className="form-grid">
          <label className="field"><span className="field-label">{t("نوع الإذن")}</span><input readOnly value={title} /></label>
          <label className="field"><span className="field-label">{t("رقم الإذن")}</span><input readOnly value={document.reference} dir="ltr" /></label>
          <label className="field"><span className="field-label">{t("التاريخ")}</span><input readOnly value={new Date(document.created_at).toLocaleString()} /></label>
          <label className="field"><span className="field-label">{t("الفرع")}</span><input readOnly value={document.branch_name} /></label>
          <label className="field"><span className="field-label">{t("المخزن")}</span><input readOnly value={document.warehouse_name} /></label>
        </div>
        <h3>{t("الأصناف")}</h3>
        <div className="table-wrap"><table><thead><tr><th>{t("كود الصنف")}</th><th>{t("الصنف")}</th><th>{t("الكمية")}</th>{canViewCost && <><th>{t("تكلفة الوحدة")}</th><th>{t("الإجمالي بالتكلفة")}</th></>}</tr></thead><tbody>
          {items.map((item) => <tr key={item.product_id}><td dir="ltr">{item.sku}</td><td>{item.product_name}{item.serials?.length ? <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>{t("الأرقام التسلسلية")}: {item.serials.join("، ")}</div> : null}</td><td>{num(item.quantity)}</td>{canViewCost && <><td>{money(item.unit_cost)}</td><td>{money(item.total_cost)}</td></>}</tr>)}
        </tbody></table></div>
        <div style={{ marginTop: 14 }}><b>{t(title === "مخزون وارد" ? "السبب أو البيان" : "سبب الصرف أو البيان")}: </b>{document.reason || "—"}</div>
        {document.qc_pending && <div style={{ marginTop: 10 }}><Alert>{t("بانتظار فحص الجودة")}</Alert></div>}
      </div>
      <div className="form-actions" style={{ marginTop: 16 }}>
        <button type="button" className="btn" onClick={onClose}>{t("common.close")}</button>
        <button type="button" className="btn btn-primary" onClick={onPrint}>{t("طباعة")}</button>
      </div>
    </Modal>
  );
}
