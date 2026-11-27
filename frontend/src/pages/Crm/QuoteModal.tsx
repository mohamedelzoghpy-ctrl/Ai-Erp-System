/** نافذة إنشاء عرض سعر للعميل المحتمل — أصناف وكميات وأسعار (مقسّم من Crm.tsx). */
import type { Dispatch, FormEvent, SetStateAction } from "react";
import { useI18n } from "../../i18n";
import { Alert, Modal } from "../../ui";
import type { Fetched } from "../../hooks";
import type { Lead, QuoteRow } from "./shared";

/** عرض سعر من قائد بيع: اختيار الأصناف والكميات ثم إنشاء العرض وربطه بالقائد. */
export function QuoteModal({ quoteLead, quoteRows, setQuoteRows, quoteBusy, error, products, warehouseList, onSubmit, onClose }: {
  quoteLead: Lead;
  quoteRows: QuoteRow[];
  setQuoteRows: Dispatch<SetStateAction<QuoteRow[]>>;
  quoteBusy: boolean;
  error: string | null;
  products: Fetched<{ id: number; name: string; sale_price: string }[]>;
  warehouseList: Fetched<{ id: number; name: string }[]>;
  onSubmit: (e: FormEvent) => void;
  onClose: () => void;
}) {
  const { t } = useI18n();
  return (
    <Modal title={`🧾 ${t("عرض سعر — ")}${quoteLead.name}`} onClose={onClose} wide>
      <Alert>{error}</Alert>
      <p className="muted" style={{ fontSize: 13, margin: "0 0 10px" }}>
        {t("سيُحوَّل القائد لعميل فعلي تلقائيًا (إن لم يتحول) وينشئ عرض سعر مربوطًا به.")}
        {warehouseList.data?.length ? "" : <><br />{t("⚠️ لا توجد مخازن — أنشئ مخزنًا أولًا")}</>}
      </p>
      <form onSubmit={onSubmit}>
        {quoteRows.map((r, i) => (
          <div key={i} style={{ display: "flex", gap: 6, marginBottom: 6, flexWrap: "wrap" }}>
            <select value={String(r.product_id)} onChange={(e) => {
              const pid = e.target.value === "" ? "" : Number(e.target.value);
              const price = (products.data ?? []).find((p) => p.id === pid)?.sale_price ?? "";
              setQuoteRows((rows) => rows.map((x, xi) => (xi === i ? { ...x, product_id: pid, unit_price: x.unit_price || String(price) } : x)));
            }} style={{ flex: 2, minWidth: 180 }}>
              <option value="">{t("اختر صنفًا…")}</option>
              {(products.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
            <input dir="ltr" type="number" min="1" step="0.001" inputMode="decimal" placeholder={t("كمية")} value={r.quantity} onChange={(e) => setQuoteRows((rows) => rows.map((x, xi) => (xi === i ? { ...x, quantity: e.target.value.replace(/[^0-9.]/g, "") } : x)))} style={{ width: 90 }} />
            <input dir="ltr" inputMode="decimal" placeholder={t("سعر")} value={r.unit_price} onChange={(e) => setQuoteRows((rows) => rows.map((x, xi) => (xi === i ? { ...x, unit_price: e.target.value.replace(/[^0-9.]/g, "") } : x)))} style={{ width: 110 }} />
            {quoteRows.length > 1 && <button type="button" className="btn-delete" onClick={() => setQuoteRows((rows) => rows.filter((_, xi) => xi !== i))}>✕</button>}
          </div>
        ))}
        <button type="button" className="btn btn-sm" onClick={() => setQuoteRows((rows) => [...rows, { product_id: "", quantity: "1", unit_price: "" }])}>+ {t("صنف")}</button>
        <div className="form-actions" style={{ marginTop: 12 }}>
          <button type="submit" className="btn btn-primary" disabled={quoteBusy || quoteRows.every((r) => r.product_id === "")}>
            {quoteBusy ? t("جارٍ الإنشاء…") : t("إنشاء عرض السعر")}
          </button>
          <button type="button" className="btn" onClick={onClose}>{t("إلغاء")}</button>
        </div>
      </form>
    </Modal>
  );
}
