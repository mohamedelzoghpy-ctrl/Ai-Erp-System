/** نموذج إنشاء أمر تصنيع جديد — اختيار المنتج والمخازن والمورد الصناعي وخط الإنتاج (مقسّم من ProductionOrders.tsx). */
import { useState } from "react";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { useAction, useFetch } from "../../hooks";
import type { Bom, ProductionLine, Warehouse } from "../../types";
import { Alert, Field, Modal } from "../../ui";
import type { FormEvent } from "react";

export function ProductionOrderForm({ products, warehouses, suppliers, lines, onClose, onSaved }: {
  products: { id: number; name: string }[];
  warehouses: Warehouse[];
  suppliers: { id: number; name: string }[];
  lines: ProductionLine[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const { t } = useI18n();
  const [productId, setProductId] = useState<number | "">("");
  const [qtyPlanned, setQtyPlanned] = useState("1");
  const [rawWh, setRawWh] = useState<number | "">("");
  const [outWh, setOutWh] = useState<number | "">("");
  const [subcontractor, setSubcontractor] = useState<number | "">("");
  const [productionLineId, setProductionLineId] = useState<number | "">("");
  const [scheduled, setScheduled] = useState("");
  const [notes, setNotes] = useState("");
  const bom = useFetch(
    () => (productId === "" ? Promise.resolve([]) : api.get<Bom[]>(`/boms?product_id=${productId}&active_only=true`)),
    `po-form-bom-${productId}`
  );
  const activeBom = (bom.data ?? []).find((b) => b.is_active) ?? null;
  const { busy, error, run } = useAction();

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (productId === "") return;
    void run(async () => {
      await api.post("/production-orders", {
        product_id: productId,
        qty_planned: Number(qtyPlanned) || 1,
        raw_warehouse_id: rawWh,
        output_warehouse_id: outWh,
        subcontractor_id: subcontractor === "" ? null : subcontractor,
        production_line_id: productionLineId === "" ? null : productionLineId,
        scheduled_date: scheduled || null,
        notes: notes.trim() || null,
      });
      onSaved();
    });
  };

  return (
    <Modal title={t("أمر تصنيع جديد")} onClose={onClose} wide>
      <form onSubmit={submit}>
        <Alert>{error}</Alert>
        <Alert kind="info">
          {productId === "" ? t("اختر المنتج النهائي — ستُستخدم قائمة المواد المفعّلة الخاصة به") :
            activeBom ? `${t("قائمة المواد المفعّلة: إصدار ")}${activeBom.version}${t(" — ناتج ")}${activeBom.output_qty}${t(" وحدة · ")}${activeBom.items.length}${t(" مكوّن")}` :
              t("⚠️ لا توجد قائمة مواد مفعّلة لهذا المنتج — أنشئها أولًا من صفحة قوائم المواد")}
        </Alert>
        <div className="form-grid">
          <Field label={t("المنتج النهائي")}>
            <select value={String(productId)} onChange={(e) => { setProductId(e.target.value === "" ? "" : Number(e.target.value)); setQtyPlanned("1"); }} required>
              <option value="">{t("— اختر المنتج —")}</option>
              {products.map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </select>
          </Field>
          <Field label={t("الكمية المخططة")}>
            <input type="number" min="1" step="1" value={qtyPlanned} onChange={(e) => setQtyPlanned(e.target.value)} required />
          </Field>
        </div>
        <div className="form-grid">
          <Field label={t("مخزن الخامات")} hint={t("يُصرف منه عند بدء التشغيل")}>
            <select value={String(rawWh)} onChange={(e) => setRawWh(e.target.value === "" ? "" : Number(e.target.value))} required>
              <option value="">{t("— اختر —")}</option>
              {warehouses.map((w) => (
                <option key={w.id} value={w.id}>{w.name}</option>
              ))}
            </select>
          </Field>
          <Field label={t("مخزن المنتج التام")} hint={t("تُضاف إليه الكميات المنتجة")}>
            <select value={String(outWh)} onChange={(e) => setOutWh(e.target.value === "" ? "" : Number(e.target.value))} required>
              <option value="">{t("— اختر —")}</option>
              {warehouses.map((w) => (
                <option key={w.id} value={w.id}>{w.name}</option>
              ))}
            </select>
          </Field>
        </div>
        <div className="form-grid">
          <Field label={t("المورد الصناعي")} hint={t("اختياري — للتصنيع الخارجي")}>
            <select value={String(subcontractor)} onChange={(e) => setSubcontractor(e.target.value === "" ? "" : Number(e.target.value))}>
              <option value="">{t("— تصنيع داخلي —")}</option>
              {suppliers.map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </select>
          </Field>
          <Field label={t("خط الإنتاج")} hint={t("اختياري — من الخطوط المعرّفة")}>
            <select value={String(productionLineId)} onChange={(e) => setProductionLineId(e.target.value === "" ? "" : Number(e.target.value))}>
              <option value="">{t("— بلا خط —")}</option>
              {lines.map((l) => (
                <option key={l.id} value={l.id}>{l.name}</option>
              ))}
            </select>
          </Field>
        </div>
        <Field label={t("تاريخ الجدولة")} hint={t("اختياري")}>
          <input type="date" value={scheduled} onChange={(e) => setScheduled(e.target.value)} />
        </Field>
        <Field label={t("ملاحظات")}>
          <textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        <div className="form-actions">
          <button type="submit" className="btn btn-primary" disabled={busy || (productId !== "" && !activeBom)}>
            {busy ? t("جارٍ الحفظ…") : t("حفظ الأمر (مسودة)")}
          </button>
          <button type="button" className="btn" onClick={onClose}>
            {t("إلغاء")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
