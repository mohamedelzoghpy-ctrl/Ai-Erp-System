import { useEffect, useState, type FormEvent } from "react";
import { api } from "../api";
import { productImageUrl } from "../imageToken";
import { useAuth } from "../auth";
import { useI18n } from "../i18n";
import { dateTime, money, num, reasonLabel } from "../format";
import { useAction, useFetch, usePagedList } from "../hooks";
import { ImportProgress, useImportProgress } from "../importProgress";
import type { Party, Product, SerialRow, StockMovement, ProductStockRow, Warehouse } from "../types";
import { Alert, Empty, Field, Loading, Lookup, Modal, PageHeader, Pager, ProductThumb } from "../ui";

export default function Products() {
  const { isManager, can } = useAuth();
  const canViewCost = can("inventory.product.cost_view");
  const { t } = useI18n();
  const [search, setSearch] = useState("");
  const [lowOnly, setLowOnly] = useState(false);
  const [showInactive, setShowInactive] = useState(false);
  const [editing, setEditing] = useState<Product | "new" | null>(null);
  const [history, setHistory] = useState<Product | null>(null);
  const [serials, setSerials] = useState<Product | null>(null);

  const products = usePagedList<Product>(
    "/products",
    { search: search.trim(), low_stock: lowOnly, is_active: showInactive ? undefined : true, with_availability: true },
    true,
    100,
  );
  const warehouses = useFetch(() => api.get<Warehouse[]>("/warehouses?limit=500"), "wh");
  const suppliers = useFetch(() => api.get<Party[]>("/suppliers?limit=1000"), "sup");
  const rows = products.data ?? [];
  const action = useAction();
  const [tmplBusy, setTmplBusy] = useState(false);
  const [tmplNote, setTmplNote] = useState<string | null>(null);
  type ImportSummary = { updated: number; created: number; errors: string[]; duplicates?: number; rows?: number };
  type ImportCheck = ImportSummary & { file: File };
  const prog = useImportProgress();
  const [pending, setPending] = useState<ImportCheck | null>(null);
  const [checking, setChecking] = useState(false);
  const [importNote, setImportNote] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);

  // وضع تعديل الأسعار: خانات تكلفة/بيع في الجدول + حفظ المتغير منها دفعة واحدة
  type PriceEdits = Record<number, { cost_price: string; sale_price: string }>;
  const [priceEdit, setPriceEdit] = useState(false);
  const [edits, setEdits] = useState<PriceEdits>({});
  const [savingPrices, setSavingPrices] = useState(false);
  const [priceNote, setPriceNote] = useState<string | null>(null);

  const togglePriceEdit = (on: boolean) => {
    setPriceEdit(on);
    setEdits({});
    setPriceNote(on ? t("وضع تعديل الأسعار مفتوح — عدّل «التكلفة» و«سعر البيع» داخل الجدول، ثم دوس «حفظ الأسعار».") : null);
    if (on) {
      const init: PriceEdits = {};
      for (const p of rows) init[p.id] = { cost_price: String(p.cost_price), sale_price: String(p.sale_price) };
      setEdits(init);
    }
  };

  const setEdit = (id: number, key: "cost_price" | "sale_price", v: string) => {
    // اكتب بيدك: عربي أو إنجليزي، نقط أو فاصلة — كل الخطوط بتتحول شكل واحد موحد هنا
    const t = v
      .replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d)))
      .replace(/[۰-۹]/g, (d) => String("۰۱۲۳۴۵۶۷۸۹".indexOf(d)))
      .replace(/[٫,،]/g, ".")
      .replace(/[^0-9.]/g, "")
      .replace(/\.(?=.*\.)/g, "");
    setEdits((prev) => ({ ...prev, [id]: { ...(prev[id] ?? { cost_price: "", sale_price: "" }), [key]: t } }));
  };

  const changedRows = rows.filter((p) => {
    const e = edits[p.id];
    if (!e) return false;
    const c = Number(e.cost_price), s = Number(e.sale_price);
    const costChanged = e.cost_price !== "" && c !== Number(p.cost_price);
    const saleChanged = e.sale_price !== "" && s !== Number(p.sale_price);
    return costChanged || saleChanged;
  });

  const savePrices = async () => {
    setSavingPrices(true);
    let n = 0;
    const errs: string[] = [];
    for (const p of changedRows) {
      const e = edits[p.id];
      const body: Record<string, string> = {};
      if (Number(e.cost_price) !== Number(p.cost_price)) body.cost_price = e.cost_price || "0";
      if (Number(e.sale_price) !== Number(p.sale_price)) body.sale_price = e.sale_price || "0";
      try {
        await api.patch(`/products/${p.id}`, body);
        n += 1;
      } catch (err) {
        errs.push(`${p.sku}: ${(err as Error).message}`);
      }
    }
    setSavingPrices(false);
    setEdits({});
    setPriceNote(`${t("تم حفظ أسعار ")}${n}${t(" صنف")}` + (errs.length ? `${t(" — أخطاء: ")}${errs.slice(0, 3).join(" | ")}` : "") );
    products.reload();
  };

  // وضع تعديل حد الطلب انتقل لصفحة «تنبيهات نقص المخزون» (LowStock) — هنا تُعدَّل الأسعار فقط، وحد الطلب من نموذج تعديل المنتج.

  const downloadTemplate = async () => {
    setTmplBusy(true);
    setTmplNote(null);
    try {
      await api.download("/products/import-template/xlsx", "products-upload-template.xlsx");
      setTmplNote(t("نزل النموذج في «التنزيلات» — املأ الأعمدة وارفعه من زرار الاستيراد."));
    } catch (e) {
      setTmplNote((e as Error).message);
    } finally {
      setTmplBusy(false);
    }
  };

  const removeProduct = (p: Product) => {
    if (!confirm(`${t("حذف ")}${t("الصنف")}${t(' "')}${p.name}${t("؟")}`)) return;
    void action.run(async () => {
      await api.del(`/products/${p.id}`);
      products.reload();
    });
  };

  // اختبار النموذج أولًا (dry run بدون تسجيل) — العدّاد يظهر في المودال ثم بعد الرفع الفعلي
  const checkFile = async (f: File) => {
    setChecking(true);
    setImportNote(null);
    try {
      const res = await prog.runJob<ImportSummary>({
        path: "/products/import/jobs",
        fields: { dry_run: true },
        file: f,
        poll: (id) => `/products/import/jobs/${id}`,
      });
      prog.reset();
      if (res) setPending({ file: f, ...res });
    } catch (e) {
      prog.reset();
      setImportNote((e as Error).message);
    } finally {
      setChecking(false);
    }
  };

  const confirmImport = async () => {
    if (!pending) return;
    setImporting(true);
    try {
      const res = await prog.runJob<ImportSummary>({
        path: "/products/import/jobs",
        fields: { dry_run: false },
        file: pending.file,
        poll: (id) => `/products/import/jobs/${id}`,
        rowsHint: pending.rows,
      });
      prog.reset();
      if (!res) return;
      setImportNote(
        `${t("العدّاد: ")}${res.created}${t(" جديد · ")}${res.updated}${t(" تحديث · ")}${res.errors.length}${t(" خطأ")}` +
          (res.errors.length ? `${t(" — آخر الأخطاء: ")}${res.errors.slice(0, 3).join(" | ")}` : ""),
      );
      setPending(null);
      products.reload();
    } catch (e) {
      setImportNote((e as Error).message);
    } finally {
      setImporting(false);
    }
  };

  return (
    <>
      <PageHeader title={t("products.title")}>
        <button className="btn products-btn btn-primary" onClick={() => setEditing("new")}>
          <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
            <path d="M10 4v12M4 10h12" />
          </svg>
          {t("products.new")}
        </button>
        <button
          className="btn products-btn btn-export"
          disabled={action.busy}
          onClick={() => void action.run(() => api.download("/products/export/xlsx", "products.xlsx"))}
        >
          <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M10 3v9m0 0l-3.5-3.5M10 12l3.5-3.5M4 14v2a1 1 0 001 1h10a1 1 0 001-1v-2" />
          </svg>
          {t("تصدير Excel")}
        </button>
        <button className="btn products-btn btn-template" disabled={tmplBusy} onClick={() => void downloadTemplate()}>
          <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M6 3h6l3 3v11a1 1 0 01-1 1H6a1 1 0 01-1-1V4a1 1 0 011-1z" />
            <path d="M12 3v3h3M7.5 10h5M7.5 13h5" />
          </svg>
          {tmplBusy ? t("… جارٍ التنزيل") : t("نموذج رفع المنتجات")}
        </button>
        <label className="btn products-btn btn-import" style={{ cursor: "pointer" }}>
          <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M10 12V3m0 0L6.5 6.5M10 3l3.5 3.5M4 14v2a1 1 0 001 1h10a1 1 0 001-1v-2" />
          </svg>
          {checking ? t("… جارٍ الاختبار") : t("استيراد Excel")}
          <input type="file" accept=".xlsx,.xls" style={{ display: "none" }} onChange={(e) => {
            const f = e.target.files?.[0];
            if (!f) return;
            void checkFile(f);
            e.target.value = "";
          }} />
        </label>
        <button className="btn-print pill-lg" onClick={() => {
          const f = document.createElement("iframe"); f.style.cssText = "position:fixed;right:0;bottom:0;border:0;width:0;height:0;"; document.body.appendChild(f); const w = f.contentWindow;
          if (!w) return;
          const rowsHtml = rows.map((p) => {
            const sup = suppliers.data?.find((s) => s.id === p.supplier_id);
            return `
            <tr>
              <td>${p.sku}</td>
              <td>${p.name}</td>
              <td>${sup?.code ?? ""}</td>
              <td>${sup?.name ?? ""}</td>
              <td>${p.unit || "—"}</td>
              <td>${money(p.cost_price)}</td>
              <td>${money(p.sale_price)}</td>
            </tr>`;
          }).join("");
          w.document.write(`<!doctype html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>${t("قائمة المنتجات")}</title>
            <style>
              body { font-family: Tahoma, Arial, sans-serif; padding: 16px; }
              h1 { text-align: center; }
              table { width: 100%; border-collapse: collapse; }
              th, td { border: 1px solid #999; padding: 6px 8px; text-align: center; }
              th { background: #eee; }
              .num { text-align: center; }
            </style></head><body>
            <h1>${t("قائمة المنتجات")}</h1>
            <table>
              <thead><tr>
                <th>${t("كود الصنف")}</th><th>${t("الاسم")}</th><th>${t("كود المورد")}</th><th>${t("اسم المورد")}</th><th>${t("الوحدة")}</th><th>${t("التكلفة")}</th><th>${t("سعر البيع")}</th>
              </tr></thead>
              <tbody>${rowsHtml}</tbody>
            </table>
            </table>
            </body></html>`);
          w.document.close(); w.focus(); setTimeout(() => { try { w.print(); } catch { /* ignore */ } }, 400); w.addEventListener("afterprint", () => setTimeout(() => f.remove(), 500)); setTimeout(() => f.remove(), 120000);
        }}>
          {t("طباعة")}
        </button>
      </PageHeader>

      {tmplNote && (
        <p style={{ marginTop: 8, padding: "8px 10px", borderRadius: 8, fontSize: 13, background: "var(--ok-bg, #e8f5e9)", color: "var(--ok-fg, #1b5e20)" }}>
          {tmplNote}
        </p>
      )}

      <ImportProgress state={prog.state} onCancel={prog.cancel} />

      {importNote && (
        <div
          dir="rtl"
          style={{
            marginTop: 8,
            padding: "10px 12px",
            borderRadius: 8,
            fontSize: 14,
            background: importNote.startsWith("العدّاد") ? "var(--ok-bg, #e8f5e9)" : "#fdecea",
            color: importNote.startsWith("العدّاد") ? "var(--ok-fg, #1b5e20)" : "#93321b",
            border: "1px solid rgba(0,0,0,0.08)",
          }}
        >
          {importNote}
        </div>
      )}

      {pending && (
        <Modal title={t("اختبار النموذج")} onClose={() => setPending(null)}>
          <p style={{ marginTop: 0, color: "var(--muted, #6B778A)", fontSize: 13 }}>
            {t("الملف: ")}<b dir="ltr">{pending.file.name}</b>{t(" — تجربة بدون تسجيل، الرفع الفعلي يتم بعد تأكيدك.")}
          </p>
          <div style={{ display: "flex", gap: 10, margin: "14px 0" }}>
            <div style={{ flex: 1, padding: 12, borderRadius: 10, background: "#e8f5e9", color: "#1b5e20", textAlign: "center" }}>
              <div style={{ fontSize: 26, fontWeight: 700 }}>{pending.created}</div>
              <div style={{ fontSize: 12 }}>{t("صنف جديد")}</div>
            </div>
            <div style={{ flex: 1, padding: 12, borderRadius: 10, background: "#e3f2fd", color: "#0d47a1", textAlign: "center" }}>
              <div style={{ fontSize: 26, fontWeight: 700 }}>{pending.updated}</div>
              <div style={{ fontSize: 12 }}>{t("تحديث صنف موجود")}</div>
            </div>
            <div style={{ flex: 1, padding: 12, borderRadius: 10, background: pending.errors.length ? "#fdecea" : "#efeef4", color: pending.errors.length ? "#93321b" : "#555", textAlign: "center" }}>
              <div style={{ fontSize: 26, fontWeight: 700 }}>{pending.errors.length}</div>
              <div style={{ fontSize: 12 }}>{t("خطأ")}</div>
            </div>
          </div>
          {pending.errors.length > 0 && (
            <ul dir="rtl" style={{ maxHeight: 140, overflowY: "auto", margin: "0 0 14px", paddingRight: 18, fontSize: 13, color: "#93321b" }}>
              {pending.errors.slice(0, 10).map((err, i) => (
                <li key={i}>{err}</li>
              ))}
              {pending.errors.length > 10 && <li>{t("… (")}{pending.errors.length - 10}{t(" أخرى)")}</li>}
            </ul>
          )}
          {(pending.duplicates ?? 0) > 0 && (
            <div style={{ marginBottom: 14, padding: "8px 10px", borderRadius: 8, background: "#fff8f1", border: "1px solid #f0c19b", fontSize: 13 }}>
              {t("⚠️ صفوف مكررة أو متداخلة داخل الملف: ")}
              <b>{pending.duplicates}</b>
              {t(" — لن تُستورد؛ صحّح الملف أو احذف الصفوف المكررة ثم أعد الاختبار.")}
            </div>
          )}
          <div style={{ display: "flex", gap: 8 }}>
            <button className="btn btn-primary" disabled={importing} onClick={() => void confirmImport()} style={{ flex: 1 }}>
              {importing ? t("… جارٍ الرفع") : `${t("تأكيد الرفع (")}${pending.created}${t(" جديد، ")}${pending.updated}${t(" تحديث)")}`}
            </button>
            <button className="btn" disabled={importing} onClick={() => setPending(null)}>
              {t("إلغاء")}
            </button>
          </div>
        </Modal>
      )}

      <div className="toolbar page-actions" style={{ marginBottom: 14 }}>
        <input placeholder={t("products.search")} value={search} onChange={(e) => setSearch(e.target.value)} style={{ minWidth: 280 }} />
        <label className="check">
          <input type="checkbox" checked={lowOnly} onChange={(e) => setLowOnly(e.target.checked)} /> {t("products.lowStock")}
        </label>
        <label className="check" style={{ marginInlineStart: 28 }}>
          <input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} /> {t("products.showInactive")}
        </label>
        <button
          className={priceEdit ? "btn btn-primary" : "btn"}
          style={{ marginInlineStart: "auto" }}
          onClick={() => togglePriceEdit(!priceEdit)}
        >
          {priceEdit ? t("✕ إغلاق وضع التعديل") : t("✏️ وضع تعديل الأسعار")}
        </button>
        {priceEdit && changedRows.length > 0 && (
          <button className="btn btn-primary" disabled={savingPrices} onClick={() => void savePrices()}>
            {savingPrices ? t("… جارٍ الحفظ") : `${t("💾 حفظ الأسعار (")}${changedRows.length}${t(")")}`}
          </button>
        )}
      </div>

      {priceNote && (
        <div
          dir="rtl"
          style={{
            marginBottom: 10,
            padding: "8px 12px",
            borderRadius: 8,
            fontSize: 13,
            background: priceNote.startsWith("تم حفظ") ? "var(--ok-bg, #e8f5e9)" : "#fff8e1",
            color: priceNote.startsWith("تم حفظ") ? "var(--ok-fg, #1b5e20)" : "#7F6000",
            border: "1px solid rgba(0,0,0,0.08)",
          }}
        >
          {priceNote}
        </div>
      )}

      <Alert>{products.error || action.error}</Alert>

      <div className="card table-wrap">
        {products.loading && !products.data ? (
          <Loading />
        ) : rows.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th style={{ width: 56 }}>{t("صورة")}</th>
                <th>{t("products.sku")}</th>
                <th>{t("products.name")}</th>
                <th className="num" title={t("الرصيد − الحجوزات الصريحة لمسودات البيع")}>{t("الرصيد")}</th>
                <th className="num" title={t("متاح للبيع الآن — الحجوزات مستبعدة")}>{t("متاح للبيع")}</th>
                <th>{t("كود المورد")}</th>
                <th>{t("اسم المورد")}</th>
                <th>{t("الوحدة")}</th>
                {canViewCost && <th className="num">{t("products.cost")}</th>}
                <th className="num">{t("products.salePrice")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {rows.map((p) => {
                const sup = suppliers.data?.find((s) => s.id === p.supplier_id);
                const edit = priceEdit ? (edits[p.id] ?? { cost_price: String(p.cost_price), sale_price: String(p.sale_price) }) : null;
                const isChanged = edit && (Number(edit.cost_price) !== Number(p.cost_price) || Number(edit.sale_price) !== Number(p.sale_price));
                const inputStyle: React.CSSProperties = { width: 95, textAlign: "end" };
                return (
                  <tr key={p.id} style={p.is_active ? undefined : { opacity: 0.55 }}>
                    <td>
                      <ProductThumb product={p} />
                    </td>
                    <td dir="ltr">{p.sku}</td>
                    <td
                      style={isChanged ? { background: "#fff8e1" } : undefined}
                    >
                      {p.name}
                      {!p.is_active && <span className="badge badge-off" style={{ marginInlineStart: 8 }}>inactive</span>}
                    </td>
                    <td className="num">{num(p.quantity)}</td>
                    <td className="num" style={{ fontWeight: 700, color: (p.available_to_promise ?? p.quantity) <= 0 ? "var(--danger)" : undefined }}>
                      {num(p.available_to_promise ?? p.quantity)}
                      {(p.reserved ?? 0) > 0 && <span className="muted" style={{ fontSize: 11, display: "block" }}>🔒 {num(p.reserved)}</span>}
                    </td>
                    <td dir="ltr" style={{ fontSize: 12 }}>{sup?.code ?? "—"}</td>
                    <td>{sup?.name ?? ""}</td>
                    <td>{p.unit || "—"}</td>
                    {canViewCost && priceEdit && isManager ? (
                      <td className="num" style={Number(edit?.cost_price) !== Number(p.cost_price) ? { background: "#fff8e1" } : undefined}>
                        <input
                          dir="ltr"
                          inputMode="decimal"
                          style={inputStyle}
                          value={edit?.cost_price ?? ""}
                          onChange={(e) => setEdit(p.id, "cost_price", e.target.value)}
                        />
                      </td>
                    ) : canViewCost ? (
                      <td className="num" style={isChanged ? { background: "#fff8e1" } : undefined}>{money(p.cost_price)}</td>
                    ) : null}
                    {priceEdit ? (
                      <td className="num" style={Number(edit?.sale_price) !== Number(p.sale_price) ? { background: "#fff8e1" } : undefined}>
                        <input
                          dir="ltr"
                          inputMode="decimal"
                          style={inputStyle}
                          value={edit?.sale_price ?? ""}
                          onChange={(e) => setEdit(p.id, "sale_price", e.target.value)}
                        />
                      </td>
                    ) : (
                      <td className="num" style={isChanged ? { background: "#fff8e1" } : undefined}>{money(p.sale_price)}</td>
                    )}
                    <td className="actions">
                      <button className="btn-edit" onClick={() => setEditing(p)}>{t("تعديل")}</button>
                      {isManager && (
                        <button className="btn-delete" onClick={() => removeProduct(p)}>
                          {t("حذف")}
                        </button>
                      )}
                      <button className="btn btn-sm" onClick={() => setHistory(p)}>
                        {t("الحركات")}
                      </button>
                      {p.serial_tracking && (
                        <button className="btn btn-sm" onClick={() => setSerials(p)}>
                          🔢 {t("الأرقام")}
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : (
          <Empty>{search || lowOnly ? t("products.noResults") : t("products.empty")}</Empty>
        )}
        <Pager list={products} />
      </div>

      {editing && (
        <ProductForm
          initial={editing === "new" ? null : editing}
          isManager={isManager}
          warehouses={warehouses.data ?? []}
          suppliers={suppliers.data ?? []}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            products.reload();
          }}
        />
      )}
      {history && <MovementsModal product={history} onClose={() => setHistory(null)} />}
      {serials && <SerialsModal product={serials} onClose={() => setSerials(null)} />}
    </>
  );
}

function ProductForm({
  initial,
  isManager,
  warehouses,
  suppliers,
  onClose,
  onSaved,
}: {
  initial: Product | null;
  isManager: boolean;
  warehouses: Warehouse[];
  suppliers: Party[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const { t } = useI18n();
  // أنواع الوحدات المتاحة لاختيارها عند إضافة/تعديل منتج
  // (القيم تُخزَّن كما هي في قاعدة البيانات — الترجمة تُطبَّق على العرض فقط)
  const PRODUCT_UNITS = ["قطعة", "علبة", "كرتونة", "عبوة", "دستة", "زجاجة", "رول", "طقم", "كجم", "جرام", "لتر", "متر", "سم"];
  const [f, setF] = useState({
    sku: initial?.sku ?? "",
    name: initial?.name ?? "",
    description: initial?.description ?? "",
    unit: initial?.unit ?? "قطعة",
    cost_price: initial?.cost_price ?? "0",
    sale_price: initial?.sale_price ?? "0",
    quantity: "0",
    reorder_level: String(initial?.reorder_level ?? 0),
    qc_required: initial?.qc_required ?? false,
    serial_tracking: initial?.serial_tracking ?? false,
    backflush_enabled: initial?.backflush_enabled ?? false,
    warranty_months: initial?.warranty_months != null ? String(initial.warranty_months) : "",
    warehouse_id: initial?.warehouse_id ? String(initial.warehouse_id) : "",
    supplier_id: initial?.supplier_id ? String(initial.supplier_id) : "",
    is_active: initial?.is_active ?? true,
    image_url: initial?.image_url ?? "",
  });
  const { busy, error, run } = useAction();
  const set = (k: keyof typeof f, v: string | boolean) => setF((p) => ({ ...p, [k]: v }));
  // المورد ككائن كامل لمكوّن البحث — يُهيأ من الصنف المُعدَّل ثم يتزامن مع supplier_id
  const [supplierPick, setSupplierPick] = useState<Party | null>(
    () => (initial?.supplier_id ? suppliers.find((s) => s.id === initial.supplier_id) ?? null : null),
  );
  const [imageFile, setImageFile] = useState<File | null>(null);
  const [imageNote, setImageNote] = useState<string | null>(null);
  const imageUrl = f.image_url.trim() || null;
  // صورة مرفوعة على الخادم → رابط بتوكن صور قصير العمر (itok) بدل توكن الجلسة الكامل
  const [uploadedPreview, setUploadedPreview] = useState<string | null>(null);
  useEffect(() => {
    if (!initial?.image_uploaded) return;
    let alive = true;
    productImageUrl(initial.id).then((url) => {
      if (alive) setUploadedPreview(url);
    });
    return () => {
      alive = false;
    };
  }, [initial?.image_uploaded, initial?.id]);
  const previewSrc = imageFile
    ? URL.createObjectURL(imageFile)
    : initial?.image_uploaded
      ? uploadedPreview
      : imageUrl;
  const currentImageTitle = initial?.image_uploaded ? t("صورة مرفوعة من الجهاز") : imageUrl ? t("صورة من رابط") : t("لا صورة بعد");

  const pickImage = (file: File | null) => {
    setImageFile(file);
    if (file && file.size > 3 * 1024 * 1024) {
      setImageNote(t("⚠️ حجم الصورة أكبر من 3 ميجابايت — اختر صورة أصغر."));
      setImageFile(null);
      return;
    }
    if (file && !file.type.startsWith("image/")) {
      setImageNote(t("⚠️ المفروض ملف صورة (PNG/JPEG/WebP/GIF)."));
      setImageFile(null);
      return;
    }
    setImageNote(null);
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const common = {
      name: f.name.trim(),
      description: f.description.trim() || null,
      unit: f.unit.trim() || "قطعة",
      sale_price: f.sale_price || "0",
      reorder_level: Number(f.reorder_level) || 0,
      qc_required: f.qc_required,
      serial_tracking: f.serial_tracking,
      backflush_enabled: f.backflush_enabled,
      warranty_months: f.warranty_months === "" ? null : Number(f.warranty_months),
      is_active: f.is_active,
      warehouse_id: f.warehouse_id ? Number(f.warehouse_id) : null,
      supplier_id: f.supplier_id ? Number(f.supplier_id) : null,
      image_url: imageUrl,
      ...(isManager ? { cost_price: f.cost_price || "0" } : {}),
    };
    void run(async () => {
      if (initial) {
        await api.patch(`/products/${initial.id}`, common);
        if (imageFile) await api.upload(`/products/${initial.id}/image`, imageFile);
      } else {
        const created = await api.post<Product>("/products", {
          ...common,
          ...(f.sku.trim() ? { sku: f.sku.trim() } : {}),
          ...(isManager ? { quantity: Number(f.quantity) || 0 } : {}),
        });
        if (imageFile) await api.upload(`/products/${created.id}/image`, imageFile);
      }
      onSaved();
    });
  };

  return (
    <Modal title={initial ? t("تعديل منتج") : t("منتج جديد")} onClose={onClose} wide>
      <form onSubmit={submit}>
        <Alert>{error}</Alert>
        <div className="form-grid">
          {!initial && <p className="field-hint">{t("سيُنشأ رمز SKU تلقائيًا من اسم المنتج عند الحفظ.")}</p>}
          <Field label={t("اسم المنتج")}>
            <input value={f.name} onChange={(e) => set("name", e.target.value)} required autoFocus={!!initial} />
          </Field>
          <Field label={t("سعر التكلفة")}>
            <input
              type="number"
              min="0"
              step="0.01"
              value={f.cost_price}
              readOnly={!isManager}
              title={isManager ? undefined : t("تعديل سعر التكلفة للمدير فقط")}
              onChange={(e) => set("cost_price", e.target.value)}
            />
          </Field>
          <Field label={t("سعر البيع")}>
            <input type="number" min="0" step="0.01" value={f.sale_price} onChange={(e) => set("sale_price", e.target.value)} />
          </Field>
          <Field label={t("الوحدة")}>
            <select value={f.unit} onChange={(e) => set("unit", e.target.value)}>
              {(f.unit && !PRODUCT_UNITS.includes(f.unit) ? [...PRODUCT_UNITS, f.unit] : PRODUCT_UNITS).map((u) => (
                <option key={u} value={u}>{t(u)}</option>
              ))}
            </select>
          </Field>
          <Field label={t("حد إعادة الطلب")}>
            <input type="number" min="0" step="1" value={f.reorder_level} onChange={(e) => set("reorder_level", e.target.value)} />
          </Field>
          <Field label={t("فحص الجودة عند الاستلام")} hint={t("مواد حساسة: مع تفعيل بوابة PO_QC_GATE يستقبل لوطها «بانتظار الفحص» ولا يُصرف حتى الاعتماد.")}>
            <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <input type="checkbox" checked={f.qc_required} onChange={(e) => set("qc_required", e.target.checked)} />
              {t("مادة حساسة تطلب فحصًا")}
            </label>
          </Field>
          <Field label={t("الأرقام التسلسلية")} hint={t("موبايلات/أجهزة: الاستلام يُسجّل الأرقام والبيع يربط رقمًا محددًا — ويمكنك تتبع الضمان برقم الجهاز.")}>
            <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <input type="checkbox" checked={f.serial_tracking} onChange={(e) => set("serial_tracking", e.target.checked)} />
              {t("تتبع الأرقام التسلسلية")}
            </label>
          </Field>
          {f.serial_tracking && (
            <Field label={t("مدة الضمان (شهور)")} hint={t("اختياري — يحسب نهاية الضمان من تاريخ الاستلام في تقرير الضمان.")}>
              <input type="number" min="0" max="120" step="1" value={f.warranty_months} onChange={(e) => set("warranty_months", e.target.value)} />
            </Field>
          )}
          <Field label={t("التصنيع السريع (Backflush)")} hint={t("منتج تجميعي بسيط: أوامره تُنتج من المسودة مباشرة وتُصرف الخامات آليًا على حجم الإنتاج الفعلي — بلا صرف مسبق. لا يناسب منتجًا بمكونات لها قوائم مواد خاصتها أو صرفًا مرحليًا.")}>
            <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <input type="checkbox" checked={f.backflush_enabled} onChange={(e) => set("backflush_enabled", e.target.checked)} />
              {t("إنتاج آلي بصرف خامات تلقائي (Backflush)")}
            </label>
          </Field>
          <Field label={t("المخزن")}>
            <select value={f.warehouse_id} onChange={(e) => set("warehouse_id", e.target.value)}>
              <option value="">{t("— بدون —")}</option>
              {warehouses.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label={t("المورد")}>
            <Lookup<Party>
              path="/suppliers"
              value={supplierPick}
              onChange={(s) => {
                setSupplierPick(s);
                set("supplier_id", s ? String(s.id) : "");
              }}
              label={(x) => x.name}
              placeholder={t("ابحث عن مورد…")}
            />
          </Field>
        </div>
        <Field label={t("الوصف")}>
          <textarea rows={2} value={f.description} onChange={(e) => set("description", e.target.value)} />
        </Field>
        <div className="product-image-field">
          <div className="product-image-preview" title={currentImageTitle}>
            {previewSrc ? (
              <img src={previewSrc} alt={t("معاينة صورة المنتج")} style={{ width: 96, height: 96, objectFit: "cover", borderRadius: 8, border: "1px solid var(--border, #d8dde6)" }} onError={(e) => { (e.currentTarget as HTMLImageElement).style.opacity = "0.25"; }} />
            ) : (
              <div style={{ width: 96, height: 96, borderRadius: 8, border: "1px dashed var(--border, #d8dde6)", display: "grid", placeItems: "center", fontSize: 40 }} aria-label={t("بدون صورة")}>📦</div>
            )}
          </div>
          <div style={{ flex: 1 }}>
            <Field label={t("رابط الصورة من الإنترنت")} hint={t("http:// أو https:// — تُستخدم لو مفيش ملف مرفوع")}>
              <input dir="ltr" type="text" placeholder="https://example.com/product.jpg" value={f.image_url} onChange={(e) => set("image_url", e.target.value)} />
            </Field>
            <Field label={t("أو ارفع صورة من جهازك")} hint={imageNote ?? t("PNG / JPEG / WebP / GIF — حتى 3 ميجابايت")}>
              <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <label className="btn btn-primary" style={{ cursor: "pointer", display: "inline-flex", alignItems: "center", gap: 6 }}>
                  {t("📁 اختر صورة من الجهاز")}
                  <input type="file" accept="image/png,image/jpeg,image/webp,image/gif" style={{ display: "none" }} onChange={(e) => pickImage(e.target.files?.[0] ?? null)} />
                </label>
                <span className="muted" style={{ fontSize: 13 }}>
                  {imageFile ? `${t("تم الاختيار: ")}${imageFile.name}` : t("لم يتم اختيار صورة")}
                </span>
              </div>
            </Field>
          </div>
        </div>
        <label className="check">
          <input type="checkbox" checked={f.is_active} onChange={(e) => set("is_active", e.target.checked)} /> active
        </label>
        <div className="form-actions">
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? t("جارٍ الحفظ…") : t("حفظ")}
          </button>
          <button type="button" className="btn" onClick={onClose}>
            {t("إلغاء")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function MovementsModal({ product, onClose }: { product: Product; onClose: () => void }) {
  const { t } = useI18n();
  const moves = useFetch(() => api.get<StockMovement[]>(`/products/${product.id}/movements`), `m${product.id}`);
  const where = useFetch(() => api.get<ProductStockRow[]>(`/products/${product.id}/stock`), `w${product.id}`);
  return (
    <Modal title={`${t("حركة المخزون — ")}${product.name}`} onClose={onClose} wide>
      <Alert>{moves.error || where.error}</Alert>
      {where.data && where.data.length > 0 && (
        <p data-testid="stock-by-warehouse">
          {t("الكمية حسب المخزن:")}{" "}
          {where.data.map((r, i) => (
            <span key={r.warehouse_id}>
              {i > 0 && " · "}
              {r.warehouse_name}: <b>{num(r.quantity)}</b>
            </span>
          ))}
        </p>
      )}
      {moves.loading && !moves.data ? (
        <Loading />
      ) : moves.data && moves.data.length > 0 ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("التاريخ")}</th>
                <th>{t("النوع")}</th>
                <th>{t("المرجع")}</th>
                <th className="num">{t("التغيير")}</th>
              </tr>
            </thead>
            <tbody>
              {moves.data.map((m) => (
                <tr key={m.id}>
                  <td>{dateTime(m.created_at)}</td>
                  <td>{reasonLabel(m.reason)}</td>
                  <td>{m.reference || "—"}</td>
                  <td className="num" dir="ltr" style={{ color: m.change < 0 ? "var(--danger)" : "var(--ok)", fontWeight: 600 }}>
                    {m.change > 0 ? `+${m.change}` : m.change}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty>{t("لا توجد حركات لهذا المنتج.")}</Empty>
      )}
    </Modal>
  );
}

/** إدارة الأرقام التسلسلية لصنف متتبع: القائمة بالحالات + إضافة أرقام (رصيد افتتاحي/جهاز موجود). */
function SerialsModal({ product, onClose }: { product: Product; onClose: () => void }) {
  const { t } = useI18n();
  const warehouses = useFetch(
    () => api.get<Warehouse[]>("/warehouses?is_active=true&limit=500").then((ws) => ws.filter((w) => !w.is_transit)),
    "serials-wh",
  );
  const [wh, setWh] = useState("");
  const [text, setText] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const serials = useFetch(
    () => api.get<SerialRow[]>(`/products/${product.id}/serials${statusFilter ? `?status=${statusFilter}` : ""}`),
    `serials-${product.id}-${statusFilter}`,
  );
  const { busy, error, run } = useAction();

  const add = () => {
    const list = text.split(/[\n,،\s]+/).map((s) => s.trim()).filter(Boolean);
    if (list.length === 0 || !wh) return;
    void run(async () => {
      await api.post(`/products/${product.id}/serials`, { serials: list, warehouse_id: Number(wh) });
      setText("");
      serials.reload();
    });
  };

  return (
    <Modal title={`🔢 ${t("الأرقام التسلسلية")} — ${product.name}`} onClose={onClose} wide>
      <Alert>{error || serials.error}</Alert>
      <div className="grid-2">
        <Field label={t("المخزن")} hint={t("أين تُسجَّل الأرقام الجديدة")}>
          <select value={wh} onChange={(e) => setWh(e.target.value)}>
            <option value="">— {t("— اختر —")} —</option>
            {(warehouses.data ?? []).map((w) => (
              <option key={w.id} value={w.id}>{w.name}</option>
            ))}
          </select>
        </Field>
        <Field label={t("الحالة")}>
          <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
            <option value="">{t("common.all")}</option>
            <option value="in_stock">{t("متاح")}</option>
            <option value="sold">{t("مباع")}</option>
          </select>
        </Field>
      </div>
      <Field label={t("إضافة أرقام")} hint={t("رقم في كل سطر (أو مفصولة بفواصل) — فريدة لكل صنف.")}>
        <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} placeholder={"IMEI-111\nIMEI-222"} />
      </Field>
      <div className="actions" style={{ marginBottom: 10 }}>
        <button className="btn btn-primary" disabled={busy || !wh || !text.trim()} onClick={add}>
          {busy ? t("جارٍ الحفظ…") : t("تسجيل الأرقام")}
        </button>
      </div>
      <div className="table-wrap" style={{ maxHeight: "40vh", overflow: "auto" }}>
        {serials.loading && !serials.data ? (
          <Loading />
        ) : serials.data && serials.data.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>{t("الرقم")}</th>
                <th>{t("المخزن")}</th>
                <th>{t("الحالة")}</th>
                <th>{t("المرجع")}</th>
                <th>{t("نهاية الضمان")}</th>
              </tr>
            </thead>
            <tbody>
              {serials.data.map((s) => (
                <tr key={s.id}>
                  <td dir="ltr" style={{ fontWeight: 600 }}>{s.serial}</td>
                  <td>{s.warehouse_name ?? "—"}</td>
                  <td>
                    <span className={`badge ${s.status === "in_stock" ? "badge-ok" : "badge-off"}`}>
                      {s.status === "in_stock" ? t("متاح") : t("مباع")}
                    </span>
                  </td>
                  <td dir="ltr" style={{ fontSize: 12 }}>{s.sale_ref ?? s.source_ref ?? "—"}</td>
                  <td>{s.warranty_end ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{t("لا أرقام مسجلة بعد")}</Empty>
        )}
      </div>
    </Modal>
  );
}
