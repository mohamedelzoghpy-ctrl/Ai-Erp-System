import { useState, type FormEvent } from "react";
import { api, qs } from "../api";
import { useI18n } from "../i18n";
import { ImportProgress, useImportProgress } from "../importProgress";
import { money, num } from "../format";
import { useAction, useFetch } from "../hooks";
import type { Party, Product, Warehouse } from "../types";
import { Alert, Loading, Modal, PageHeader } from "../ui";

// ---------------------------------------------------------------- shared import machinery
interface Err {
  row?: number | null;
  error: string;
  party?: string | null;
  product?: string | null;
  warehouse?: string | null;
}
type Skips = Record<string, number>;
interface ImportReply {
  preview?: boolean;
  rows?: number;
  created?: number;
  updated?: number;
  changes?: number;
  changed_qty?: number;
  products?: number;
  applied?: number;
  applied_products?: number;
  movements?: number;
  duplicates?: number;
  warehouse_id?: number;
  batch?: string;
  skipped?: Skips;
  errors: Err[];
  sample?: Record<string, unknown>[];
}

/** Skip labels are built per call with t() so they render per-language. */
function skipsText(skips?: Skips, t: (k: string) => string = String): string {
  if (!skips) return "";
  const labels: Record<string, string> = {
    totals_rows: t("صفوف الإجماليات"),
    empty_rows: t("صفوف فارغة"),
    no_new_value: t("دون كمية جديدة"),
    no_change: t("دون تغيير"),
    sample_rows: t("صفوف نموذجية"),
  };
  const parts = Object.entries(labels)
    .filter(([k]) => skips[k])
    .map(([k, label]) => `${label}: ${num(skips[k])}`);
  return parts.length ? parts.join(" · ") : "";
}

function entityOf(e: Err): string {
  return e.party ?? e.product ?? e.warehouse ?? "";
}

/** Errors list + a downloadable CSV report. */
function ErrorsBox({ errors }: { errors: Err[] }) {
  const { t } = useI18n();
  if (!errors?.length) return null;
  const dl = () => {
    const lines = ["الصف,الكيان,الخطأ"];
    for (const e of errors) {
      const cells = [e.row ?? "", entityOf(e), e.error ?? ""].map((c) => `"${String(c).replace(/"/g, '""')}"`);
      lines.push(cells.join(","));
    }
    const blob = new Blob(["\ufeff" + lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "import-errors.csv";
    a.click();
    URL.revokeObjectURL(a.href);
  };
  return (
    <div className="card" style={{ border: "1px solid #f0c19b", background: "#fff8f1", padding: 10, marginTop: 8, textAlign: "match-parent" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <b style={{ color: "var(--danger, #b3261e)", fontSize: 13 }}>
          {t("dataio.errors")} ({num(errors.length)})
        </b>
        <button type="button" className="btn btn-sm" onClick={dl}>{t("dataio.dlErrors")}</button>
      </div>
      <table style={{ marginTop: 6, fontSize: 12.5 }}>
        <thead>
          <tr><th>{t("الصف")}</th><th>{t("الكيان")}</th><th>{t("الخطأ")}</th></tr>
        </thead>
        <tbody>
          {errors.slice(0, 30).map((e, i) => (
            <tr key={i}>
              <td dir="ltr">{e.row ?? "—"}</td>
              <td>{entityOf(e) || "—"}</td>
              <td style={{ color: "var(--danger, #b3261e)" }}>{e.error}</td>
            </tr>
          ))}
          {errors.length > 30 && <tr><td colSpan={3} className="muted">… {num(errors.length - 30)} {t("أخطاء أخرى — نزّل التقرير الكامل")}</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

/** The dry-run modal: what will change + errors, before touching anything. */
function PreviewModal({
  title, data, busy, onConfirm, onClose,
}: { title: string; data: ImportReply; busy: boolean; onConfirm: () => void; onClose: () => void }) {
  const { t } = useI18n();
  const SAMPLE_LABEL: Record<string, string> = {
    row: t("الصف"), code: t("الرمز"), name: t("الاسم"), opening: t("الرصيد الافتتاحي"), result: t("النتيجة"),
    product: t("الصنف"), current: t("الحالي"), new: t("الجديد"), delta: t("التغيير"), warehouse: t("المخزن"),
  };
  const counts: string[] = [];
  if (data.rows != null) counts.push(`${t("صفوف مقروءة: ")}${num(data.rows)}`);
  if (data.created != null) counts.push(`${t("قادم جديد: ")}${num(data.created)}`);
  if (data.updated != null) counts.push(`${t("تحديث: ")}${num(data.updated)}`);
  if (data.changes != null) counts.push(`${t("تغييرات كمية: ")}${num(data.changes)}`);
  if (data.changed_qty != null) counts.push(`${t("صافي الكميات: ")}${data.changed_qty > 0 ? "+" : ""}${num(data.changed_qty)}`);
  if (data.products != null) counts.push(`${t("أصناف: ")}${num(data.products)}`);
  if (data.duplicates) counts.push(`${t("مكرر/متداخل داخل الملف: ")}${num(data.duplicates)}`);
  const sample = data.sample ?? [];
  const keys = sample.length ? Object.keys(sample[0]).filter((k) => SAMPLE_LABEL[k]) : [];
  const sk = skipsText(data.skipped, t);
  const errCount = (data.errors ?? []).length;
  return (
    <Modal title={title} onClose={onClose} wide>
      <div style={{ display: "flex", gap: 14, flexWrap: "wrap", marginBlock: 6 }}>
        {counts.map((c) => (
          <span key={c} className="chip" style={{ background: "#eef3fb", padding: "6px 12px", borderRadius: 20, fontWeight: 600, fontSize: 13 }}>{c}</span>
        ))}
      </div>
      {errCount > 0 && (
        <div style={{ marginTop: 8, padding: "8px 10px", borderRadius: 8, background: "#fff8f1", border: "1px solid #f0c19b", fontSize: 13 }}>
          {t("تنبيه: ")}
          {num(errCount)}
          {t(" صفًا به أخطاء أو تداخل — راجعها ниже قبل التأكيد، ولن تُستورد.")}
        </div>
      )}
      {sk && <p className="muted" style={{ marginTop: 4 }}>{t("dataio.skippedHeader")}{sk}</p>}
      {keys.length > 0 && (
        <div className="card table-wrap" style={{ maxHeight: "40vh", overflow: "auto", marginTop: 8 }}>
          <table>
            <thead>
              <tr>{keys.map((k) => <th key={k}>{SAMPLE_LABEL[k]}</th>)}</tr>
            </thead>
            <tbody>
              {sample.map((r, i) => (
                <tr key={i}>
                  {keys.map((k) => (
                    <td key={k} dir={k === "row" || /qty|opening|new|current|delta/.test(k) ? "ltr" : undefined}>
                      {String(r[k] ?? "—")}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <ErrorsBox errors={data.errors ?? []} />
      <p className="muted" style={{ fontSize: 12.5 }}>{t("dataio.previewNote")}</p>
      <div className="form-actions">
        <button className="btn btn-primary" disabled={busy || (data.errors ?? []).some((e) => !e.row)} onClick={onConfirm}>
          {busy ? t("dataio.importing") : t("dataio.confirm")}
        </button>
        <button type="button" className="btn" onClick={onClose}>{t("common.cancel")}</button>
      </div>
    </Modal>
  );
}

/** File/sheet-url picker + preview + confirm flow, reused by every import button. */
function ImportBlock({
  label, allowUrl = false, onDone, disabled = false, disabledTitle, jobFields,
}: {
  label: string;
  allowUrl?: boolean;
  onDone: () => void;
  disabled?: boolean;
  disabledTitle?: string;
  jobFields: Record<string, string | number | boolean | undefined | null>;
}) {
  const { t } = useI18n();
  const prog = useImportProgress();
  const [busy, setBusy] = useState(false);
  const [previewData, setPreviewData] = useState<ImportReply | null>(null);
  const [result, setResult] = useState<string | null>(null);
  const [resultErrors, setResultErrors] = useState<Err[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sheetUrl, setSheetUrl] = useState("");
  const [urlMode, setUrlMode] = useState(false);
  const [src, setSrc] = useState<{ f?: File; url?: string } | null>(null);  // remembered between preview & confirm

  const run = async (f: File | null, url: string | null, isPreview: boolean) => {
    setBusy(true);
    setError(null);
    if (isPreview) setSrc(f ? { f } : url ? { url } : null);
    try {
      if (!f && !url) {
        setError(t("dataio.needSource"));
        return;
      }
      const reply = await prog.runJob<ImportReply>({
        path: "/data-io/jobs",
        fields: { ...jobFields, preview: isPreview, url: url || undefined },
        file: f,
        poll: (id) => `/data-io/jobs/${id}`,
        rowsHint: previewData?.rows,
      });
      if (!reply) return; // cancelled
      prog.reset();
      if (reply.preview) {
        setPreviewData(reply);
      } else {
        setPreviewData(null);
        setResult(summarizeDone(reply));
        setResultErrors(reply.errors?.length ? reply.errors : null);
        onDone();
      }
    } catch (e) {
      prog.reset();
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const summarizeDone = (r: ImportReply): string => {
    const parts: string[] = [];
    if (r.created != null) parts.push(`${num(r.created)}${t(" جديد")}`);
    if (r.updated != null) parts.push(`${num(r.updated)}${t(" تحديث")}`);
    if (r.applied != null) parts.push(`${t("تم تعديل ")}${num(r.applied)}${t(" صنف")}`);
    if (r.applied_products != null) parts.push(`${t("تم تعديل أرصدة ")}${num(r.applied_products)}${t(" صنف عبر المخازن")}`);
    if (r.changed_qty != null) parts.push(`${t("صافي التغيير ")}${r.changed_qty > 0 ? "+" : ""}${num(r.changed_qty)}`);
    const sk = skipsText(r.skipped, t);
    return `${label} — ${parts.join(" · ") || t("تم")}` + (sk ? `${t(" · متخطى (")}${sk}${t(")")}` : "") + (r.errors?.length ? `${t(" · أخطاء: ")}${num(r.errors.length)}` : "");
  };

  const pick = (e: FormEvent<HTMLInputElement>) => {
    const el = e.target as HTMLInputElement;
    const f = el.files?.[0];
    el.value = "";
    if (f) void run(f, null, true);
  };

  return (
    <>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        {disabled ? (
          <button type="button" className="btn btn-primary" disabled title={disabledTitle} style={{ opacity: 0.55 }}>
            {t("dataio.import")}
          </button>
        ) : (
          <label className="btn btn-primary" style={{ cursor: busy ? "wait" : "pointer", opacity: busy ? 0.7 : 1 }}>
            {busy ? t("dataio.importing") : label}
            <input type="file" accept=".xlsx,.xls,.csv,.txt" style={{ display: "none" }} disabled={busy} onChange={pick} />
          </label>
        )}
        {allowUrl && (
          <button type="button" className="btn" onClick={() => setUrlMode((m) => !m)} title={t("dataio.sheetUrlTitle")}>
            🌐
          </button>
        )}
      </div>
      {allowUrl && urlMode && (
        <div style={{ display: "flex", gap: 6, marginTop: 8 }}>
          <input
            value={sheetUrl}
            placeholder={t("dataio.sheetUrl")}
            onChange={(e) => setSheetUrl(e.target.value)}
            dir="ltr"
            style={{ flex: 1 }}
          />
          <button type="button" className="btn" disabled={busy || !sheetUrl.trim()} onClick={() => void run(null, sheetUrl.trim(), true)}>
            {t("dataio.importFromUrl")}
          </button>
        </div>
      )}
      <Alert>{error}</Alert>
      <ImportProgress state={prog.state} onCancel={prog.cancel} />
      {result && (
        <p style={{ background: "var(--ok-bg, #e8f5e9)", color: "var(--ok-fg, #1b5e20)", padding: "8px 10px", borderRadius: 8, fontSize: 13 }}>
          {result}
        </p>
      )}
      <ErrorsBox errors={resultErrors ?? []} />
      {previewData && (
        <PreviewModal
          title={t("dataio.previewTitle")}
          data={previewData}
          busy={busy}
          onClose={() => setPreviewData(null)}
          onConfirm={() => {
            setPreviewData(null);
            void run(src?.f ?? null, src?.url ?? null, false);
          }}
        />
      )}
    </>
  );
}

// ---------------------------------------------------------------- party cards
function PartyIOCard({ kind, title }: { kind: "customer" | "supplier"; title: string }) {
  const { t } = useI18n();
  const list = useFetch<Party[]>(() => api.get<Party[]>(`/${kind === "customer" ? "customers" : "suppliers"}?limit=500`), `dataio-${kind}`);
  const dl = useAction();
  const rows = list.data ?? [];
  const totalOpening = rows.reduce((s, p) => s + Number(p.opening_balance || 0), 0);
  const totalBalance = rows.reduce((s, p) => s + Number(p.balance || 0), 0);
  return (
    <div className="card" style={{ padding: 16 }}>
      <h3 style={{ margin: "0 0 6px" }}>{title}</h3>
      <p className="muted" style={{ margin: "0 0 12px", fontSize: 13 }}>{t("dataio.hintNoBalance")}</p>
      {list.loading && !list.data ? (
        <Loading />
      ) : (
        <div className="kpis" style={{ gridTemplateColumns: "repeat(3, 1fr)", gap: 8, marginBottom: 12 }}>
          <div className="card kpi" style={{ padding: "10px 12px" }}>
            <div className="label">{t("dataio.count")}</div>
            <div className="value">{num(rows.length)}</div>
          </div>
          <div className="card kpi" style={{ padding: "10px 12px" }}>
            <div className="label">{t("dataio.totalOpening")}</div>
            <div className="value" dir="ltr">{money(totalOpening)}</div>
          </div>
          <div className="card kpi" style={{ padding: "10px 12px" }}>
            <div className="label">{t("dataio.totalBalance")}</div>
            <div className="value" dir="ltr">{money(totalBalance)}</div>
          </div>
        </div>
      )}
      <Alert>{dl.error}</Alert>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
        <button className="btn" disabled={dl.busy} onClick={() => void dl.run(() => api.download(`/data-io/parties/export/xlsx${qs({ kind })}`, `parties-${kind}.xlsx`))}>{t("dataio.export")}</button>
        <button className="btn" disabled={dl.busy} onClick={() => void dl.run(() => api.download(`/data-io/parties/template/xlsx${qs({ kind })}`, `parties-template-${kind}.xlsx`))}>{t("dataio.template")}</button>
        <button className="btn" disabled={dl.busy} onClick={() => void dl.run(() => api.download(`/data-io/parties/template/xlsx${qs({ kind, minimal: 1 })}`, `parties-fast-template-${kind}.xlsx`))}>{t("dataio.fastTemplate")}</button>
      </div>
      <ImportBlock
        jobFields={{ kind: "parties", party_kind: kind }}
        label={t("dataio.import")}
        allowUrl
        onDone={() => list.reload()}
      />
    </div>
  );
}

// ---------------------------------------------------------------- warehouses card
function WarehouseIOCard() {
  const { t } = useI18n();
  const list = useFetch<Warehouse[]>(() => api.get<Warehouse[]>("/warehouses?limit=500"), "dataio-wh");
  const products = useFetch<Product[]>(() => api.get<Product[]>("/products?limit=1000"), "dataio-wh-products");
  const [whId, setWhId] = useState("");
  const [warehouseOverride, setWarehouseOverride] = useState(false);
  const [exportBusy, setExportBusy] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [undoBusy, setUndoBusy] = useState(false);
  const [undoResult, setUndoResult] = useState<string | null>(null);
  const [undoError, setUndoError] = useState<string | null>(null);

  const totalQty = (products.data ?? []).reduce((s, p) => s + (p.quantity || 0), 0);
  const stockValue = (products.data ?? []).reduce((s, p) => s + (p.quantity || 0) * Number(p.cost_price), 0);
  const warehouses = list.data ?? [];
  const effectiveWhId = whId || (!warehouseOverride && warehouses.length === 1 ? String(warehouses[0].id) : "");
  const selected = warehouses.find((w) => String(w.id) === effectiveWhId) ?? null;

  const exportStock = async () => {
    if (!effectiveWhId) return;
    setExportBusy(true);
    setExportError(null);
    try {
      const warehouse = selected;
      await api.download(`/data-io/warehouses/stock/xlsx?warehouse_id=${effectiveWhId}`, `stock-${warehouse?.code || effectiveWhId}.xlsx`);
    } catch (e) {
      setExportError(e instanceof Error ? e.message : String(e));
    } finally {
      setExportBusy(false);
    }
  };

  const exportFile = async (path: string, name: string) => {
    setExportBusy(true);
    setExportError(null);
    try {
      await api.download(path, name);
    } catch (e) {
      setExportError(e instanceof Error ? e.message : String(e));
    } finally {
      setExportBusy(false);
    }
  };

  const undo = async () => {
    if (!effectiveWhId) return;
    if (!confirm(`${t("تراجع عن آخر رفع رصيد على «")}${selected?.name}${t("»؟ ستُعكس كل التغييرات التي أدخلها الرفع الأخير.")}`)) return;
    setUndoBusy(true);
    setUndoError(null);
    setUndoResult(null);
    try {
      const res = await api.post<{ products: number; changed_qty: number }>(`/data-io/warehouses/stock/undo?warehouse_id=${effectiveWhId}`);
      setUndoResult(`${t("تم التراجع: عكس رصيد ")}${num(res.products)}${t(" صنف (صافي ")}${res.changed_qty > 0 ? "+" : ""}${num(res.changed_qty)}${t(")")}`);
      products.reload();
    } catch (e) {
      setUndoError(e instanceof Error ? e.message : String(e));
    } finally {
      setUndoBusy(false);
    }
  };

  return (
    <div className="card" style={{ padding: 16 }}>
      <h3 style={{ margin: "0 0 6px" }}>{t("dataio.warehouses")}</h3>
      <p className="muted" style={{ margin: "0 0 12px", fontSize: 13 }}>{t("dataio.warehouseHint")}</p>
      {list.loading && !list.data ? (
        <Loading />
      ) : (
        <div className="kpis" style={{ gridTemplateColumns: "repeat(3, 1fr)", gap: 8, marginBottom: 12 }}>
          <div className="card kpi" style={{ padding: "10px 12px" }}>
            <div className="label">{t("dataio.count")}</div>
            <div className="value">{num((list.data ?? []).length)}</div>
          </div>
          <div className="card kpi" style={{ padding: "10px 12px" }}>
            <div className="label">{t("dataio.totalQty")}</div>
            <div className="value" dir="ltr">{num(totalQty)}</div>
          </div>
          <div className="card kpi" style={{ padding: "10px 12px" }}>
            <div className="label">{t("dataio.stockValue")}</div>
            <div className="value" dir="ltr">{money(stockValue)}</div>
          </div>
        </div>
      )}

      {(list.data ?? []).length === 0 && !list.loading && !effectiveWhId && (
        <p style={{ background: "var(--warn-bg, #fff8f1)", border: "1px solid var(--warn-border, #f0c19b)", color: "var(--warn-fg, #7a4b00)", padding: "8px 12px", borderRadius: 8, fontSize: 13 }}>
          <b>{t("dataio.noWarehouses")}</b> — {t("dataio.noWarehousesHint")}
        </p>
      )}
      <select value={effectiveWhId} aria-label={t("المخزن المستهدف")} style={{ marginBottom: 10, width: "100%" }}
        onChange={(e) => { setWhId(e.target.value); setWarehouseOverride(true); setUndoResult(null); setUndoError(null); }}>
        <option value="">{t("dataio.pickWarehouse")}</option>
        {(list.data ?? []).map((w) => (<option key={w.id} value={w.id}>{w.name} ({w.code})</option>))}
      </select>
      <Alert>{exportError || undoError}</Alert>
      {undoResult && (
        <p style={{ background: "var(--ok-bg, #e8f5e9)", color: "var(--ok-fg, #1b5e20)", padding: "8px 10px", borderRadius: 8, fontSize: 13 }}>{undoResult}</p>
      )}
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", marginBottom: 14 }}>
        <button type="button" className="btn" disabled={!effectiveWhId || exportBusy} title={!effectiveWhId ? t("dataio.pickFirst") : undefined} onClick={() => void exportStock()} style={{ opacity: !effectiveWhId ? 0.55 : 1 }}>
          {exportBusy ? t("جارٍ التصدير…") : t("dataio.stockExport")}
        </button>
        <button type="button" className="btn" disabled={!effectiveWhId || undoBusy} title={!effectiveWhId ? t("dataio.pickFirst") : t("dataio.undoTitle")} onClick={() => void undo()} style={{ opacity: !effectiveWhId ? 0.55 : 1 }}>
          {undoBusy ? t("جارٍ التراجع…") : t("dataio.undo")}
        </button>
      </div>
      {!effectiveWhId && (list.data ?? []).length > 0 && (
        <p className="muted" style={{ margin: "-8px 0 14px", fontSize: 12.5 }}>💡 {t("dataio.pickFirstHint")}</p>
      )}

      <h3 style={{ fontSize: 14 }}>{t("استيراد رصيد مخزن")}</h3>
      <p className="muted" style={{ fontSize: 12.5, margin: "0 0 8px" }}>{t("راجع الكميات والتكرارات قبل تأكيد استيراد الرصيد.")}</p>
      <ImportBlock
        jobFields={{ kind: "warehouse_stock", warehouse_id: effectiveWhId ? Number(effectiveWhId) : undefined }}
        label={t("استيراد رصيد المخزن المحدد")}
        disabled={!effectiveWhId}
        disabledTitle={t("dataio.pickFirst")}
        onDone={() => products.reload()}
      />

      <h3 style={{ fontSize: 14, marginTop: 18 }}>{t("dataio.warehouses")}</h3>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
        <button type="button" className="btn" disabled={exportBusy} onClick={() => void exportFile("/data-io/warehouses/export/xlsx", "warehouses.xlsx")}>{t("dataio.export")}</button>
        <button type="button" className="btn" disabled={exportBusy} onClick={() => void exportFile("/data-io/warehouses/template/xlsx", "warehouses-template.xlsx")}>{t("dataio.template")}</button>
      </div>
      <ImportBlock
        jobFields={{ kind: "warehouses" }}
        label={t("dataio.import")}
        allowUrl
        onDone={() => list.reload()}
      />

      <h3 style={{ fontSize: 14, marginTop: 18 }}>{t("مصفوفة أرصدة كل المخازن")}</h3>
      <p className="muted" style={{ fontSize: 12.5, margin: "0 0 8px" }}>{t("يمكن تنزيل نموذج المصفوفة، وتعديل أعمدة الكميات الجديدة فقط، ثم مراجعته قبل الاستيراد.")}</p>
      <div style={{ display: "flex", gap: 8, marginBottom: 10 }}>
        <button type="button" className="btn" disabled={exportBusy} onClick={() => void exportFile("/data-io/stock-matrix/xlsx", "stock-matrix.xlsx")}>{t("تنزيل مصفوفة المخزون")}</button>
      </div>
      <ImportBlock
        jobFields={{ kind: "stock_matrix" }}
        label={t("استيراد مصفوفة المخزون")}
        onDone={() => products.reload()}
      />
    </div>
  );
}

// ---------------------------------------------------------------- pages
// كل مجموعة بيانات في صفحة مستقلة — تُعرض كعناصر في القائمة المنسدلة «استيراد وتصدير البيانات».

export function DataIOCustomers() {
  const { t } = useI18n();
  return (
    <>
      <PageHeader title={t("استيراد وتصدير العملاء")} />
      <p className="muted" style={{ marginTop: 0 }} dir="rtl">{t("dataio.hint")}</p>
      <PartyIOCard kind="customer" title={t("dataio.customers")} />
    </>
  );
}

export function DataIOSuppliers() {
  const { t } = useI18n();
  return (
    <>
      <PageHeader title={t("استيراد وتصدير الموردين")} />
      <p className="muted" style={{ marginTop: 0 }} dir="rtl">{t("dataio.hint")}</p>
      <PartyIOCard kind="supplier" title={t("dataio.suppliers")} />
    </>
  );
}

export function DataIOWarehouses() {
  const { t } = useI18n();
  return (
    <>
      <PageHeader title={t("استيراد وتصدير المخازن")} />
      <p className="muted" style={{ marginTop: 0 }} dir="rtl">{t("dataio.hint")}</p>
      <WarehouseIOCard />
    </>
  );
}
