import { useMemo, useState, type FormEvent } from "react";
import { api } from "../api";
import { money, num } from "../format";
import { useAction, useFetch, usePagedList } from "../hooks";
import { useI18n } from "../i18n";
import type { Branch, IncomingStockReceipt, Product, StockDocument, Warehouse } from "../types";
import { Alert, Field, Lookup, Modal, PageHeader, Pager } from "../ui";
import { normalizeQuantityInput } from "../quantity";
import { createStockPrintTarget, printStockDocument } from "../stockPrint";
import { StockDocumentPreview } from "../StockDocumentPreview";
import { useAuth } from "../auth";

export default function IncomingStock() {
  const { t, lang } = useI18n();
  const { can } = useAuth();
  const canViewCost = can("inventory.product.cost_view");
  const branches = useFetch(() => api.get<Branch[]>("/company/branches"), "incoming-stock-branches");
  const warehouses = useFetch(() => api.get<Warehouse[]>("/warehouses?is_active=true&limit=500"), "incoming-stock-warehouses");
  const [view, setView] = useState<"list" | "create">("list");
  const [search, setSearch] = useState("");
  const [editingDoc, setEditingDoc] = useState<StockDocument | null>(null);
  const [previewDoc, setPreviewDoc] = useState<StockDocument | null>(null);
  const [editLines, setEditLines] = useState<Array<{ movement_id?: number; product: Product | null; quantity: string }>>([]);
  const [editNote, setEditNote] = useState("");
  const [docBusy, setDocBusy] = useState(false);
  const [docError, setDocError] = useState<string | null>(null);
  const list = usePagedList<StockDocument>("/incoming-stock", { search: search.trim() });
  const [branchId, setBranchId] = useState("");
  const [warehouseId, setWarehouseId] = useState("");
  const [selectedProduct, setSelectedProduct] = useState<Product | null>(null);
  const [quantity, setQuantity] = useState("");
  const [note, setNote] = useState("");
  const [serialText, setSerialText] = useState("");
  const [lastReceipt, setLastReceipt] = useState<IncomingStockReceipt | null>(null);
  const { busy, error, setError, run } = useAction();

  const branchList = branches.data ?? [];
  const warehouseList = warehouses.data ?? [];
  const selectedBranch = branchList.find((branch) => String(branch.id) === branchId);
  const matchingWarehouses = selectedBranch
    ? warehouseList.filter((warehouse) => warehouse.branch_id === selectedBranch.id && !warehouse.is_transit)
    : [];
  const productId = selectedProduct ? String(selectedProduct.id) : "";
  const serials = useMemo(() => serialText.split(/[\n,،;]+/).map((serial) => serial.trim()).filter(Boolean), [serialText]);
  const incomingQuantity = Number(quantity);
  const serialCountValid = !selectedProduct?.serial_tracking || (
    Number.isInteger(incomingQuantity) && serials.length === incomingQuantity && new Set(serials).size === serials.length
  );

  const openEdit = (doc: StockDocument) => {
    setEditingDoc(doc);
    setEditLines((doc.items?.length ? doc.items : [{ movement_id: doc.id, product_id: doc.product_id, product_name: doc.product_name, sku: doc.sku, quantity: doc.quantity }]).map((item) => ({
      movement_id: item.movement_id,
      product: { id: item.product_id, name: item.product_name, sku: item.sku } as Product,
      quantity: String(item.quantity),
    })));
    setEditNote(doc.reason); setDocError(null);
  };
  const editDocument = async () => {
    if (!editingDoc || !editLines.length || editLines.some((line) => !line.product || !Number.isFinite(Number(line.quantity)) || Number(line.quantity) < 1)) return;
    setDocBusy(true); setDocError(null);
    try {
      await api.patch(`/incoming-stock/${encodeURIComponent(editingDoc.reference)}`, {
        items: editLines.map((line) => ({ movement_id: line.movement_id, product_id: line.product!.id, quantity: Number(line.quantity) })), note: editNote,
      });
      setEditingDoc(null); list.reload();
    } catch (e) { setDocError((e as Error).message); } finally { setDocBusy(false); }
  };
  const printSavedDocument = (doc: StockDocument) => {
    const printWindow = createStockPrintTarget();
    if (!printWindow) return;
    printStockDocument(printWindow, {
      language: lang, title: t("مخزون وارد"), reference: doc.reference, createdAt: doc.created_at,
      branch: doc.branch_name, warehouse: doc.warehouse_name, sku: doc.sku,
      product: doc.product_name, quantity: doc.quantity, reason: doc.reason,
      unitCost: doc.unit_cost ? money(doc.unit_cost) : null,
      totalCost: doc.total_cost ? money(doc.total_cost) : null,
      items: doc.items?.map((item) => ({
        sku: item.sku, product: item.product_name, quantity: item.quantity,
        unitCost: item.unit_cost ? money(item.unit_cost) : null,
        totalCost: item.total_cost ? money(item.total_cost) : null,
      })),
      serials: doc.items?.flatMap((item) => item.serials ?? []),
    }, canViewCost);
  };
  const deleteDocument = async (doc: StockDocument) => {
    if (!window.confirm(`${t("هل تريد حذف الإذن")}: ${doc.reference}؟`)) return;
    setDocBusy(true); setDocError(null);
    try { await api.del(`/incoming-stock/${encodeURIComponent(doc.reference)}`); list.reload(); }
    catch (e) { setDocError((e as Error).message); }
    finally { setDocBusy(false); }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!branchId || !warehouseId || !productId || !Number.isFinite(incomingQuantity) || incomingQuantity < 1 || !serialCountValid) return;
    const printWindow = window.open("", "_blank");
    void run(async () => {
      try {
      const saved = await api.post<IncomingStockReceipt>("/incoming-stock", {
        branch_id: Number(branchId),
        warehouse_id: Number(warehouseId),
        product_id: Number(productId),
        quantity: incomingQuantity,
        note: note.trim() || null,
        serials: selectedProduct?.serial_tracking ? serials : [],
      });
      const printStarted = printStockDocument(printWindow, {
        language: lang, title: t("مخزون وارد"), reference: saved.reference, createdAt: saved.created_at,
        branch: saved.branch_name, warehouse: saved.warehouse_name, sku: saved.sku,
        product: saved.product_name, quantity: saved.quantity, reason: saved.reason,
        unitCost: saved.unit_cost ? money(saved.unit_cost) : null,
        totalCost: saved.total_cost ? money(saved.total_cost) : null,
        serials: selectedProduct?.serial_tracking ? serials : [],
      }, canViewCost);
      if (!printStarted) setError(t("تم الحفظ، لكن المتصفح منع نافذة الطباعة. اسمح بالنوافذ المنبثقة لهذا الموقع ثم أعد المحاولة."));
      setLastReceipt(saved);
      setView("list");
      list.reload();
      setQuantity("");
      setNote("");
      setSerialText("");
      } catch (e) {
        printWindow?.close();
        throw e;
      }
    });
  };

  return (
    <>
      <PageHeader title={t("inventory.incomingStock")}>
        {view === "list" ? <button className="btn btn-primary" type="button" onClick={() => { setLastReceipt(null); setView("create"); }}>{t("إضافة مخزون وارد جديد")}</button> : <button className="btn" type="button" onClick={() => setView("list")}>{t("العودة إلى الأذون")}</button>}
      </PageHeader>
      {view === "list" ? (
        <>
          {lastReceipt && <Alert kind="info">{t("تم تسجيل المخزون الوارد")}: <b dir="ltr">{lastReceipt.reference}</b> · {lastReceipt.product_name} · {t("الكمية")}: {num(lastReceipt.quantity)}{lastReceipt.qc_pending && <span> · {t("الصنف بانتظار فحص الجودة قبل الصرف")}</span>}</Alert>}
          <div className="card card-pad">
            <input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder={t("ابحث برقم الإذن أو الصنف أو الكود أو البيان")} aria-label={t("بحث") } />
            {list.error && <Alert>{list.error}</Alert>}{docError && <Alert>{docError}</Alert>}
            <div className="table-wrap" style={{ marginTop: 12 }}><table><thead><tr><th>{t("رقم الإذن")}</th><th>{t("التاريخ")}</th><th>{t("الفرع")}</th><th>{t("المخزن")}</th><th>{t("الصنف")}</th><th>{t("الكمية")}</th><th style={{ textAlign: "left" }}>{t("البيان")}</th></tr></thead><tbody>
              {list.loading ? <tr><td colSpan={7} className="muted">{t("جارٍ التحميل…")}</td></tr> : list.data?.length ? list.data.map((doc) => <tr key={doc.id}><td dir="ltr"><b>{doc.reference}</b></td><td>{new Date(doc.created_at).toLocaleString()}</td><td>{doc.branch_name}</td><td>{doc.warehouse_name}</td><td>{doc.sku} — {doc.product_name}{doc.qc_pending && <small className="muted"> · {t("بانتظار فحص الجودة")}</small>}</td><td>{num(doc.quantity)}</td><td style={{ textAlign: "left" }}><div style={{ display: "flex", gap: 6, whiteSpace: "nowrap", justifyContent: "flex-end" }}><span>{doc.reason || "—"}</span><button type="button" className="btn-view" disabled={docBusy} onClick={() => setPreviewDoc(doc)} aria-label={`${t("معاينة")} ${doc.reference}`}>{t("معاينة")}</button><button type="button" className="btn-edit" disabled={docBusy} onClick={() => openEdit(doc)} aria-label={`${t("تعديل")} ${doc.reference}`}>{t("تعديل")}</button><button type="button" className="btn-print" disabled={docBusy} onClick={() => printSavedDocument(doc)} aria-label={`${t("طباعة")} ${doc.reference}`}>{t("طباعة")}</button><button type="button" className="btn-delete" disabled={docBusy} onClick={() => void deleteDocument(doc)} aria-label={`${t("حذف")} ${doc.reference}`}>{t("حذف")}</button></div></td></tr>) : <tr><td colSpan={7} className="muted">{t("لا توجد أذون محفوظة")}</td></tr>}
            </tbody></table></div>
            <Pager list={list} />
          </div>
          {previewDoc && <StockDocumentPreview document={previewDoc} title={t("مخزون وارد")} canViewCost={canViewCost} onClose={() => setPreviewDoc(null)} onPrint={() => printSavedDocument(previewDoc)} />}
          {editingDoc && <Modal title={`${t("تعديل الإذن")} ${editingDoc.reference}`} onClose={() => !docBusy && setEditingDoc(null)} wide><div className="card card-pad" style={{ marginBottom: 16 }}><div className="form-grid"><Field label={t("رقم الإذن")}><input readOnly value={editingDoc.reference} dir="ltr" /></Field><Field label={t("التاريخ")}><input readOnly value={new Date(editingDoc.created_at).toLocaleString()} /></Field><Field label={t("الفرع")}><input readOnly value={editingDoc.branch_name} /></Field><Field label={t("المخزن")}><input readOnly value={editingDoc.warehouse_name} /></Field></div><h3>{t("الأصناف")}</h3>{editLines.map((line, index) => <div key={line.movement_id ?? `new-${index}`} className="form-grid" style={{ alignItems: "end", marginBottom: 12 }}><Field label={t("الصنف")}><Lookup<Product> path="/products" params={{ is_active: true, stock_warehouse_id: editingDoc.warehouse_id }} value={line.product} onChange={(product) => setEditLines((prev) => prev.map((item, i) => i === index ? { ...item, product, movement_id: product?.id === editingDoc.product_id ? line.movement_id : undefined } : item))} label={(product) => `${product.sku} — ${product.name}${product.warehouse_quantity != null ? ` · ${num(product.warehouse_quantity)}` : ""}`} text={(product) => `${product.sku} — ${product.name}`} placeholder={t("ابحث عن صنف") } minSearchLength={1} allResults /></Field><Field label={t("الكمية الواردة")}><input type="text" inputMode="decimal" dir="ltr" value={line.quantity} onChange={(event) => setEditLines((prev) => prev.map((item, i) => i === index ? { ...item, quantity: normalizeQuantityInput(event.target.value, can("inventory.product.integer_quantity")) } : item))} /></Field>{canViewCost && line.product && <Field label={t("تكلفة الوحدة الحالية")}><input readOnly value={money(line.product.cost_price)} /></Field>}<button className="btn btn-sm" type="button" disabled={docBusy || editLines.length <= 1} onClick={() => setEditLines((prev) => prev.filter((_, i) => i !== index))}>{t("حذف")}</button></div>)}<button className="btn btn-sm" type="button" onClick={() => setEditLines((prev) => [...prev, { product: null, quantity: "1" }])}>{t("إضافة صنف")}</button><Field label={t("السبب أو البيان")}><input value={editNote} maxLength={200} onChange={(event) => setEditNote(event.target.value)} /></Field></div>{docError && <Alert>{docError}</Alert>}<div className="form-actions"><button className="btn" disabled={docBusy} onClick={() => setEditingDoc(null)}>{t("common.cancel")}</button><button className="btn btn-primary" disabled={docBusy || !editLines.length || editLines.some((line) => !line.product || Number(line.quantity) < 1)} onClick={() => void editDocument()}>{docBusy ? t("جارٍ الحفظ…") : t("common.save")}</button></div></Modal>}

        </>
      ) : <>
      <p className="muted" style={{ marginTop: -8, marginBottom: 16 }}>
        {t("إضافة كمية لصنف مسجل مسبقًا في فرع ومخزن محددين — تستخدم تكلفة الصنف الحالية ولا تنشئ موردًا أو فاتورة شراء.")}
      </p>
      {error && <Alert kind="error">{error}</Alert>}
      {branches.error || warehouses.error ? <Alert>{branches.error || warehouses.error}</Alert> : null}
      {lastReceipt && (
        <Alert kind="info">
          {t("تم تسجيل المخزون الوارد")}: <b dir="ltr">{lastReceipt.reference}</b> · {lastReceipt.product_name} · {t("الكمية")}: {num(lastReceipt.quantity)}{canViewCost && <> · {t("تكلفة الوحدة")}: {money(lastReceipt.unit_cost)} · {t("الإجمالي بالتكلفة")}: {money(lastReceipt.total_cost)}</>}
          {lastReceipt.qc_pending && <span> · {t("الصنف بانتظار فحص الجودة قبل الصرف")}</span>}
        </Alert>
      )}

      <form className="card card-pad" onSubmit={submit}>
        <div className="form-grid">
          <Field label={t("الفرع")}>
            <select
              value={branchId}
              onChange={(event) => { setBranchId(event.target.value); setWarehouseId(""); setSelectedProduct(null); setQuantity(""); setSerialText(""); }}
              required
              aria-label={t("الفرع")}
            >
              <option value="">— {t("اختر الفرع")} —</option>
              {branchList.filter((branch) => branch.is_active).map((branch) => (
                <option key={branch.id} value={branch.id}>{branch.name} ({branch.code})</option>
              ))}
            </select>
          </Field>
          <Field label={t("المخزن")}>
            <select
              value={warehouseId}
              onChange={(event) => { setWarehouseId(event.target.value); setSelectedProduct(null); setQuantity(""); setSerialText(""); }}
              required
              disabled={!branchId}
              aria-label={t("المخزن")}
            >
              <option value="">— {branchId ? t("اختر مخزن الفرع") : t("اختر الفرع أولًا")} —</option>
              {matchingWarehouses.map((warehouse) => (
                <option key={warehouse.id} value={warehouse.id}>{warehouse.name} ({warehouse.code})</option>
              ))}
            </select>
          </Field>
          <Field label={t("الصنف")} hint={t("ابحث بالاسم أو الكود؛ تظهر الأصناف النشطة ذات الرصيد في المخزن المختار فقط.")}>
            <Lookup<Product>
              path="/products"
              params={{ is_active: true, stock_warehouse_id: Number(warehouseId), min_qty: 0.001 }}
              value={selectedProduct}
              onChange={(product) => { setSelectedProduct(product); setQuantity(""); setSerialText(""); }}
              label={(product) => `${product.sku} — ${product.name} · ${t("الرصيد المتاح")}: ${num(product.warehouse_quantity ?? 0)}`}
              placeholder={t("ابحث بالاسم أو الكود")}
              limit={1000}
              allResults
              minSearchLength={1}
              disabled={!warehouseId}
            />
          </Field>
          <Field label={t("الكمية الواردة")}>
            <input
              type="text"
              inputMode="decimal"
              dir="ltr"
              min="1"
              value={quantity}
              onChange={(event) => setQuantity(normalizeQuantityInput(event.target.value, can("inventory.product.integer_quantity")))}
              required
              aria-label={t("الكمية الواردة")}
            />
          </Field>
          <Field label={t("تكلفة الوحدة الحالية")} hint={t("تُستخدم التكلفة المسجلة للصنف دون تغيير سعر تكلفته.")}>
            <input readOnly value={canViewCost && selectedProduct ? money(selectedProduct.cost_price) : (selectedProduct ? t("مخفية حسب الصلاحية") : "—")} aria-label={t("تكلفة الوحدة الحالية")} />
          </Field>
          {canViewCost && (
            <Field label={t("القيمة المضافة للمخزون بالتكلفة")}>
              <input readOnly value={selectedProduct && incomingQuantity > 0 ? money(Number(selectedProduct.cost_price) * incomingQuantity) : "—"} aria-label={t("القيمة المضافة للمخزون بالتكلفة")} />
            </Field>
          )}
          <Field label={t("السبب أو البيان")} hint={t("اختياري — مثل هدية أو عينة أو منحة")}>
            <input value={note} onChange={(event) => setNote(event.target.value)} maxLength={200} placeholder={t("هدية / مخزون وارد بدون مورد")} aria-label={t("السبب أو البيان")} />
          </Field>
        </div>

        {selectedProduct?.serial_tracking && (
          <Field label={t("الأرقام التسلسلية")} hint={`${t("أدخل رقمًا لكل وحدة مستلمة، سطرًا أو فاصلة لكل رقم.")} (${serials.length}/${Number.isInteger(incomingQuantity) ? incomingQuantity : "—"})`}>
            <textarea
              value={serialText}
              onChange={(event) => setSerialText(event.target.value)}
              rows={4}
              required
              aria-label={t("الأرقام التسلسلية")}
              placeholder={t("رقم تسلسلي في كل سطر")}
            />
            {!serialCountValid && <span className="field-hint" style={{ color: "var(--danger)" }}>{t("عدد الأرقام يجب أن يساوي الكمية، من دون تكرار.")}</span>}
          </Field>
        )}

        <div className="form-actions">
          <button className="btn btn-primary" type="submit" disabled={busy || !branchId || !warehouseId || !productId || incomingQuantity < 1 || !serialCountValid}>
            {busy ? t("جارٍ الحفظ…") : t("حفظ وطباعة") }
          </button>
        </div>
      </form>

      <div className="card card-pad" style={{ marginTop: 16 }}>
        <b>{t("ملاحظات محاسبية وتشغيلية")}</b>
        <ul className="muted" style={{ marginBottom: 0, lineHeight: 1.9 }}>
          <li>{t("تُضاف الكمية إلى رصيد المخزن المختار، وتبقى تكلفة الصنف كما هي.")}</li>
          <li>{t("تُسجّل قيمة الوارد على حساب المخزون مقابل فروقات المخزون بالتكلفة الحالية.")}</li>
          <li>{t("لا يُنشأ مورد أو أمر شراء أو رصيد مستحقات.")}</li>
          <li>{t("الأصناف المتتبعة بالجودة تظل معلقة حتى اعتماد الفحص، والأصناف المتسلسلة تتطلب رقمًا لكل وحدة.")}</li>
        </ul>
      </div>
      </>}
    </>
  );
}
