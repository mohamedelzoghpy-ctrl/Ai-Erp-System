/** نموذج إنشاء/تعديل الفاتورة (شراء أو مبيعات) — بنود الأصناف والخصم والضريبة والعملة (مقسّم من Orders.tsx). */
import { useEffect, useState } from "react";
import { api } from "../../api";
import { toast } from "../../toast";
import { useAuth } from "../../auth";
import { useI18n } from "../../i18n";
import { dateTime, money } from "../../format";
import { useAction, useFetch } from "../../hooks";
import type { Order, Party, Product, SalesRep, Warehouse } from "../../types";
import { Alert, Field, Lookup, Modal } from "../../ui";
import type { FormEvent } from "react";
import type { KindConfig } from "./shared";

// ---------------------------------------------------------------- new order
interface Line {
  key: number;
  product: Product | null;
  quantity: string;
  price: string;
}

let lineKey = 1;
const newLine = (): Line => ({ key: lineKey++, product: null, quantity: "1", price: "" });

export function OrderForm({
  cfg,
  warehouses,
  edit,
  onClose,
  onSaved,
}: {
  cfg: KindConfig;
  warehouses: Warehouse[];
  /** عند التعديل: أمر شراء (مسودة تُعدَّل مباشرة، أو مستلم يُعكس استلامه ويُعاد بالبيانات الجديدة) — يُحمَّل في الفورم ويُحفظ عبر PUT بنفس الرقم */
  edit?: Order | null;
  onClose: () => void;
  onSaved: (id: number, saved?: Order) => void;
}) {
  const { user } = useAuth();
  const { t } = useI18n();
  const safes = useFetch(() => api.get<{ id: number; name: string; is_active: boolean; branch_id: number }[]>("/safes"), "purchase-order-safes");
  const currencies = useFetch(() => api.get<{ id: number; code: string; name: string; rate: string; is_active: boolean }[]>("/currencies"), "order-form-currencies");
  // استخراج الخصم الأصلي من ملاحظات الأمر المُنشأة عند الحفظ: "الخصم: X (Y%)" أو "الخصم: X"
  const editDiscount = (() => {
    const m = (edit?.notes ?? "").match(/الخصم: [\d.]+ \(([\d.]+)%\)/);
    if (m) return { mode: "percent" as const, value: m[1] };
    const amt = edit ? Number(edit.discount_amount ?? 0) : 0;
    return { mode: "amount" as const, value: amt > 0 ? String(amt) : "" };
  })();
  const [party, setParty] = useState<Party | null>(edit ? ({ id: edit[cfg.partyField] ?? 0, name: edit.party_name ?? "" } as Party) : null);
  const [warehouse, setWarehouse] = useState(edit ? String(edit.warehouse_id) : warehouses.length === 1 ? String(warehouses[0].id) : "");
  const [paymentMode, setPaymentMode] = useState<"cash" | "credit">("credit");
  const [safeId, setSafeId] = useState("");
  const [discountMode, setDiscountMode] = useState<"amount" | "percent">(editDiscount.mode);
  const [discountValue, setDiscountValue] = useState(editDiscount.value);
  const [taxEnabled, setTaxEnabled] = useState(edit ? Number(edit.tax_amount) > 0 : true);
  const [currencyId, setCurrencyId] = useState(edit ? String(edit.currency_id ?? "") : "");
  const [fxRate, setFxRate] = useState(edit ? String(edit.exchange_rate ?? "") : "");
  const selectedCurrency = (currencies.data ?? []).find((x) => String(x.id) === currencyId);
  // ملاحظات المستخدم فقط — بدون ما تُنسخ معها الخصم/الضريبة المُولَّدة تلقائيًا في الملاحظات
  const [notes, setNotes] = useState(() =>
    (edit?.notes ?? "").split(" · ").filter((x) => !x.startsWith("الخصم:") && !x.startsWith("ضريبة القيمة المضافة")).join(" · ").trim(),
  );
  const reps = useFetch(() => api.get<SalesRep[]>("/reps?active_only=true"), "sales-order-reps");
  const [repId, setRepId] = useState("");
  const [lines, setLines] = useState<Line[]>(edit ? [] : [newLine()]);
  const { busy, error, run } = useAction();

  // عند التعديل: تحميل بيانات الأصناف الكاملة للبنود المحفوظة (السعر يُحفظ كما هو — مش سعر التكلفة الافتراضي)
  useEffect(() => {
    if (!edit) return;
    let alive = true;
    void Promise.all(edit.items.map(async (it) => {
      let product: Product | null = null;
      try { product = await api.get<Product>(`/products/${it.product_id}`); } catch { /* صنف محذوف — يُترك فارغًا للاختيار اليدوي */ }
      return { key: lineKey++, product, quantity: String(it.quantity), price: String(it[cfg.priceField] ?? "0") };
    })).then((ls) => { if (alive) setLines(ls); });
    return () => { alive = false; };
  }, [edit, cfg.priceField]);

  const isPurchaseOrder = cfg.priceField === "unit_cost";
  const [docType, setDocType] = useState<"order" | "quotation">("order");
  // استلام لاحق: تحفظ فاتورة الشراء مسودة تُستلم لاحقًا كليًا أو جزئيًا
  const [laterReceive, setLaterReceive] = useState(false);

  // Picking a warehouse resets the safe; the selector below derives a branch default.
  const branchId = warehouses.find((w) => String(w.id) === warehouse)?.branch_id;
  const branchSafe = (safes.data ?? []).find((s) => s.is_active && s.branch_id === branchId);
  const effectiveSafeId = safeId || (branchSafe ? String(branchSafe.id) : "");
  const pickWarehouse = (id: string) => {
    setWarehouse(id);
    setSafeId("");
  };
  const defaultPrice = (p: Product | undefined) => (p ? (cfg.priceField === "unit_cost" ? p.cost_price : p.sale_price) : "");

  const patch = (key: number, change: Partial<Line>) => setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...change } : l)));
  const pickProduct = (key: number, p: Product | null) => patch(key, { product: p, price: p ? String(Number(defaultPrice(p))) : "" });

  const lineTotal = (l: Line) => (Number(l.quantity) || 0) * (Number(l.price) || 0);
  const total = lines.reduce((s, l) => s + lineTotal(l), 0);
  const filled = lines.filter((l) => l.product);
  const discountAmount = discountMode === "percent" ? total * (Number(discountValue) || 0) / 100 : Number(discountValue) || 0;
  const taxableAmount = Math.max(0, total - discountAmount);
  const vatAmount = taxEnabled ? Math.round(taxableAmount * 0.14 * 100) / 100 : 0;
  const netInvoice = taxableAmount + vatAmount;
  const validDiscount = Number.isFinite(Number(discountValue || 0)) && Number(discountValue || 0) >= 0 && (discountMode === "percent" ? Number(discountValue || 0) <= 100 : discountAmount <= total);
  const valid = !!party && !!warehouse && filled.length > 0 && validDiscount && (!isPurchaseOrder || paymentMode === "credit" || !!effectiveSafeId) && filled.every((l) => Number.isInteger(Number(l.quantity)) && Number(l.quantity) > 0 && Number(l.price) >= 0);

  const pickCurrency = (id: string) => {
    setCurrencyId(id);
    const cur = (currencies.data ?? []).find((x) => String(x.id) === id);
    setFxRate(cur ? String(cur.rate) : "");
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!valid) return;
    void run(async () => {
      const base = {
        [cfg.partyField]: party!.id,
        warehouse_id: Number(warehouse),
        notes: notes.trim() || null,
        discount_mode: discountMode,
        discount_value: discountValue || "0",
        tax_rate: taxEnabled ? "14" : "0",
        ...(currencyId ? { currency_id: Number(currencyId) } : {}),
        items: filled.map((l) => ({ product_id: l.product!.id, quantity: Number(l.quantity), [cfg.priceField]: l.price })),
      };
      const created = edit
        ? await api.put<Order>(`${cfg.path}/${edit.id}`, base)
        : await api.post<Order>(cfg.path, {
          ...base,
          ...(isPurchaseOrder ? { payment_mode: paymentMode, safe_id: paymentMode === "cash" ? Number(effectiveSafeId) : null, auto_receive: !laterReceive } : { rep_id: repId === "" ? null : Number(repId), safe_id: effectiveSafeId === "" ? null : Number(effectiveSafeId), document_type: docType }),
        });
      const saved = edit && isPurchaseOrder
        ? await api.get<Order>(`${cfg.path}/${created.id}`)
        : created;
      onSaved(created.id, saved);
      // فاتورة شراء جديدة: الطباعة تفتح مع الحفظ (فشلها لا يلغي الحفظ الناجح)
      if (!edit && isPurchaseOrder) {
        void api.printPdf(`${cfg.path}/${created.id}/pdf`)
          .catch((e) => toast(`${t("تم الحفظ بنجاح، لكن فشلت الطباعة: ")}${(e as Error).message}`));
      }
    });
  };

  return (
    <Modal title={edit ? `${t("تعديل")} ${cfg.orderWord} #${edit.id}` : cfg.newLabel.replace("+ ", "")} onClose={onClose} fullscreen>
      <form onSubmit={submit} className="purchase-order-editor">
        <Alert>{error || (isPurchaseOrder ? safes.error : null)}</Alert>
        <section className="quotation-editor" aria-label={t("بيانات الفاتورة")}>
          <header className="quotation-editor-head">
            <h2>{edit ? `${t("تعديل")} ${cfg.orderWord} #${edit.id}` : cfg.newLabel.replace("+ ", "")}</h2>
            {edit && isPurchaseOrder && (
              <span className="badge" role="status" style={{ background: "#fff4d6", color: "#9a6700", fontSize: 12, fontWeight: 700 }}>
                ✏️ {t("وضع تعديل أمر الشراء")} PO-{edit.id} — {t("الحفظ يحدّثه بنفس الرقم")}
              </span>
            )}
            <div>{cfg.partyField === "customer_id" ? t("رقم المسودة") : t("رقم الفاتورة")}: <strong>{edit ? `#${edit.id}` : t("يُولَّد عند الحفظ")}</strong></div>
            <div>{t("التاريخ: ")}<strong>{dateTime(edit ? edit.created_at : new Date().toISOString())}</strong></div>
          </header>
          <div className="quotation-editor-meta pos-document-meta">
            <div className="quotation-meta-column">
              <Field label={cfg.partyLabel}>
                <Lookup<Party> path={cfg.partyPath} params={{ is_active: true }} value={party} onChange={setParty} label={(p) => p.name} placeholder={`${t("ابحث عن ")}${cfg.partyLabel}…`} autoFocus />
                {!isPurchaseOrder && party && party.credit_limit != null && (() => {
                  const limit = Number(party.credit_limit);
                  const used = Number(party.balance ?? 0);
                  const remaining = Math.max(0, limit - used);
                  const usagePct = limit > 0 ? Math.round((used / limit) * 100) : 0;
                  const danger = usagePct >= 80;
                  return (
                    <span className="field-hint" style={danger ? { color: "#b91c1c", fontWeight: 700 } : undefined}>
                      {danger ? "⚠️ " : ""}{t("الحد الائتماني: ")}{money(party.credit_limit)} · {t("المستحق: ")}{money(party.balance ?? "0")} ({usagePct}%) · {t("المتبقي: ")}{money(remaining)}{danger ? ` — ${t("قارب على تجاوز الحد!")}` : ""}
                    </span>
                  );
                })()}
              </Field>
              <Field label={t("اسم المخزن")}>
                <select value={warehouse} onChange={(e) => pickWarehouse(e.target.value)} required>
                  <option value="">{t("— اختر المخزن —")}</option>
                  {warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
                </select>
              </Field>
            </div>
            <div className="quotation-meta-column">
              {isPurchaseOrder ? <>
                <Field label={t("مسؤول المشتريات")}>
                  <input value={user?.full_name || user?.username || ""} readOnly aria-label={t("مسؤول المشتريات")} />
                </Field>
                {edit ? (
                  <span className="field-hint">
                    {edit.status === "received"
                      ? t("الأمر مستلم — الحفظ يعكس الاستلام القديم ويعيد استلام البيانات الجديدة ويحسب متوسط التكلفة من جديد.")
                      : t("المسودة تُعدَّل بدون أي حركة مخزون — الدفع والاستلام يتمان من تفاصيل الفاتورة عند وصول البضاعة.")}
                  </span>
                ) : <>
                <Field label={t("طريقة الدفع")}>
                  <select value={laterReceive ? "credit" : paymentMode} onChange={(e) => setPaymentMode(e.target.value as "cash" | "credit")} aria-label={t("طريقة الدفع")} disabled={laterReceive} title={laterReceive ? t("الدفع النقدي مع الاستلام اللاحق يتم من شاشة المدفوعات بعد الاستلام") : undefined}>
                    <option value="cash" disabled={laterReceive}>{t("نقدي")}</option>
                    <option value="credit">{t("آجل")}</option>
                  </select>
                </Field>
                {paymentMode === "cash" && !laterReceive && <Field label={t("اسم الخزينة")}>
                  <select value={effectiveSafeId} onChange={(e) => setSafeId(e.target.value)} required aria-label={t("اسم الخزينة")}>
                    <option value="">{t("— اختر الخزينة —")}</option>
                    {(safes.data ?? []).filter((safe) => safe.is_active).map((safe) => <option key={safe.id} value={safe.id}>{safe.name}</option>)}
                  </select>
                </Field>}
                </>}
              </> : <>
                {!isPurchaseOrder && (
                  <Field label={t("نوع المستند")}>
                    <select value={docType} onChange={(e) => setDocType(e.target.value as "order" | "quotation")} aria-label={t("نوع المستند")}>
                      <option value="order">{t("فاتورة (تخصم من المخزون)")}</option>
                      <option value="quotation">{t("عرض سعر (لا يخصم)")}</option>
                    </select>
                  </Field>
                )}
                <Field label={t("مندوب المبيعات")}>
                  <select value={repId} onChange={(e) => setRepId(e.target.value)} aria-label={t("مندوب المبيعات")}>
                    <option value="">{t("— بدون مندوب —")}</option>
                    {(reps.data ?? []).map((rep) => <option key={rep.id} value={rep.id}>{rep.name}</option>)}
                  </select>
                </Field>
                <Field label={t("اسم الخزينة")}>
                  <select value={effectiveSafeId} onChange={(e) => setSafeId(e.target.value)} aria-label={t("اسم الخزينة")}>
                    <option value="">{t("— اختر الخزينة —")}</option>
                    {(safes.data ?? []).filter((safe) => safe.is_active).map((safe) => <option key={safe.id} value={safe.id}>{safe.name}</option>)}
                  </select>
                </Field>
              </>}
            </div>
          </div>
        </section>

        <div className="card card-pad pos-items-card purchase-order-items">
        <table className="lines">
          <thead>
            <tr>
              <th>{t("المنتج")}</th>
              <th style={{ width: 90 }}>{t("الكمية")}</th>
              <th style={{ width: 130 }}>{cfg.priceLabel}</th>
              <th className="num" style={{ width: 130 }}>
                {t("الإجمالي")}
              </th>
              <th style={{ width: 36 }} />
            </tr>
          </thead>
          <tbody>
            {lines.map((l) => {
              const p = l.product;
              return (
                <tr key={l.key}>
                  <td>
                    <Lookup<Product>
                      path="/products"
                      params={{ is_active: true }}
                      value={l.product}
                      onChange={(x) => pickProduct(l.key, x)}
                      label={(x) => `${x.name} (${x.sku}) — ${t("المتاح ")}${x.quantity}`}
                      text={(x) => `${x.name} (${x.sku})`}
                      placeholder={t("ابحث بالاسم أو الكود…")}
                    />
                  </td>
                  <td>
                    <input type="number" min="1" step="1" value={l.quantity} onChange={(e) => patch(l.key, { quantity: e.target.value })} aria-label={t("الكمية")} />
                  </td>
                  <td>
                    <input type="number" min="0" step="0.01" value={l.price} onChange={(e) => patch(l.key, { price: e.target.value })} aria-label={cfg.priceLabel} />
                  </td>
                  <td className="num">{money(lineTotal(l))}</td>
                  <td>
                    {lines.length > 1 && (
                      <button type="button" className="icon-btn" onClick={() => setLines((ls) => ls.filter((x) => x.key !== l.key))} aria-label={t("delete السطر")}>
                        ✕
                      </button>
                    )}
                    {cfg.priceField === "unit_price" && p && Number(l.quantity) > p.quantity && (
                      <span className="low" title={t("الكمية أكبر من المتاح حالياً")} style={{ marginInlineStart: 4 }}>
                        ⚠
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {edit && lines.length === 0 && <p className="muted" style={{ fontSize: 13, margin: "6px 0" }}>{t("جارٍ تحميل الأصناف…")}</p>}
        <button type="button" className="btn btn-sm" onClick={() => setLines((ls) => [...ls, newLine()])}>
          {t("+ إضافة سطر")}
        </button>
        </div>

        <section className="card card-pad pos-summary-card purchase-order-summary">
          <div className="purchase-cost-breakdown">
            <div className="pos-summary-total">
              <span className="label">{t("إجمالي الأصناف")}</span>
              <strong>{money(total)}</strong>
            </div>
            {isPurchaseOrder && (
              <Field label={t("الخصم")}>
                <div className="pos-discount-inputs">
                  <select value={discountMode} onChange={(e) => setDiscountMode(e.target.value as "amount" | "percent")} aria-label={t("نوع الخصم")}>
                    <option value="amount">{t("قيمة")}</option>
                    <option value="percent">{t("نسبة مئوية")}</option>
                  </select>
                  <input dir="ltr" type="number" min="0" max={discountMode === "percent" ? 100 : total} step="0.01" value={discountValue} onChange={(e) => setDiscountValue(e.target.value)} aria-label={t("قيمة الخصم")} placeholder={discountMode === "percent" ? "0%" : "0.00"} />
                </div>
                <span className="field-hint">{t("قيمة الخصم: ")}{money(discountAmount)}</span>
                {!validDiscount && <span className="field-hint low">{t("الخصم لا يتجاوز إجمالي الأصناف.")}</span>}
              </Field>
            )}
            <Field label={t("العملة")} hint={t("اختياري — الافتراضي جنيه. الدفاتر تبقى بالجنيه دائمًا")}>
              <select value={currencyId} onChange={(e) => pickCurrency(e.target.value)}>
                <option value="">{t("جنيه مصري (EGP)")}</option>
                {(currencies.data ?? []).filter((x) => x.is_active).map((x) => (
                  <option key={x.id} value={x.id}>{x.code} — {x.name}</option>
                ))}
              </select>
            </Field>
            {currencyId && (
              <Field label={t("سعر الصرف")} hint={`${t("الفاتورة الأجنبية ≈")} ${money(netInvoice / (Number(fxRate) || 1))} ${selectedCurrency?.code ?? ""}`}>
                <input dir="ltr" type="number" step="0.000001" min={0.000001} value={fxRate} onChange={(e) => setFxRate(e.target.value)} />
              </Field>
            )}
            <Field label={t("ضريبة القيمة المضافة")}>
              <select value={taxEnabled ? "with-tax" : "without-tax"} onChange={(e) => setTaxEnabled(e.target.value === "with-tax")} aria-label={t("تطبيق ضريبة القيمة المضافة")}>
                <option value="with-tax">{t("بالضريبة (14%)")}</option>
                <option value="without-tax">{t("بدون ضريبة")}</option>
              </select>
              <span className="field-hint">{t("قيمة الضريبة: ")}{money(vatAmount)}</span>
            </Field>
            <div className="pos-summary-total pos-summary-net">
              <span className="label">{t("صافي قيمة الفاتورة")}</span>
              <strong>{money(netInvoice)}</strong>
            </div>
          </div>
          {!isPurchaseOrder && (
            <Field label={t("مندوب المبيعات")}>
              <select value={repId} onChange={(e) => setRepId(e.target.value)} aria-label={t("مندوب المبيعات")}>
                <option value="">{t("— بدون مندوب —")}</option>
                {(reps.data ?? []).filter((r) => r.is_active).map((r) => (
                  <option key={r.id} value={r.id}>{r.name}</option>
                ))}
              </select>
            </Field>
          )}
          <Field label={t("ملاحظات")}>
            <textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
          {isPurchaseOrder && !edit && (
            <Field label={t("طريقة الاستلام")} hint={laterReceive ? t("تُحفظ كمسودة — استلم كليًا أو جزئيًا من تفاصيل الفاتورة عند وصول البضاعة.") : t("يتم استلام البضاعة وتحديث المخزون فور حفظ الفاتورة.")}>
              <select value={laterReceive ? "later" : "now"} onChange={(e) => setLaterReceive(e.target.value === "later")} aria-label={t("طريقة الاستلام")}>
                <option value="now">{t("استلام فوري (كما هو متعارف)")}</option>
                <option value="later">{t("استلام لاحق — مسودة (يدعم الاستلام الجزئي)")}</option>
              </select>
            </Field>
          )}
          <p className="muted" style={{ fontSize: 13, textAlign: "center", margin: "4px 0 0" }}>
            {edit
              ? edit.status === "received"
                ? t("تعديل أمر مستلم: يُخصم الاستلام القديم ويُعاد الجديد — تأكد أن الأصناف المُستلمة لم تُصرف بعد.")
                : t("تعديل مسودة شراء — الأرصدة لا تتغير. عند وصول البضاعة استلم من تفاصيل الفاتورة.")
              : cfg.partyField === "customer_id"
              ? t("تُحفظ كمسودة مبيعات بدون أي خصم من الأرصدة — التحويل إلى فاتورة مبيعات هو الذي يخصم المخزون.")
              : laterReceive ? t("تُحفظ كمسودة شراء بلا حركة مخزون حتى الاستلام.")
              : t("يتم استلام البضاعة وتحديث المخزون فور حفظ الفاتورة.")}
          </p>
          <div className="pos-summary-actions">
            <button type="submit" className="btn btn-primary pos-summary-primary" disabled={busy || !valid}>
              {busy ? t("جارٍ الحفظ…") : edit ? t("حفظ التعديلات") : cfg.partyField === "customer_id" ? t("حفظ المسودة") : t("🖨 حفظ وطباعة")}
            </button>
            <button type="button" className="btn" onClick={onClose}>{t("إلغاء")}</button>
          </div>
        </section>
      </form>
    </Modal>
  );
}
