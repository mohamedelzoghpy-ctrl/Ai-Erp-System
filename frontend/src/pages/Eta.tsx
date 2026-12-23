import { useState, type FormEvent } from "react";
import { toast } from "../toast";
import { api, fetchBlob } from "../api";
import { useAction, useFetch } from "../hooks";
import { ImportProgress, useImportProgress } from "../importProgress";
import type { EtaSubmission } from "../types";
import { money, num } from "../format";
import { Alert, Empty, Field, Loading, Modal, PageHeader } from "../ui";

type Tab = "queue" | "statuses" | "archive" | "incoming" | "settings";

/** رد استيراد فواتير الموردين الواردة (معاينة أو تطبيق) — المكرر يُتخطى ويُبلَّغ عنه. */
interface EtaImportReply {
  preview: boolean;
  rows: number;
  will_create?: number;
  imported: number;
  duplicates: number;
  duplicate_notes?: string[];
  errors: string[];
  sample?: { row: number; issuer: string; internal_id: string; lines: number; total: number; result: string }[];
}

function StatusBadge({ status }: { status: string }) {
  return (
    <span style={{
      padding: "2px 10px", borderRadius: 999, fontSize: 12, fontWeight: 700,
      background: status === "valid" ? "rgba(21,128,61,.12)" : status === "invalid" ? "rgba(185,28,28,.12)" : "rgba(245,158,11,.15)",
      color: status === "valid" ? "#15803d" : status === "invalid" ? "#b91c1c" : "#b45309",
    }}>
      {status === "valid" ? "مقبولة ✓" : status === "invalid" ? "مرفوضة ✖" : status === "submitted" ? "مُرسلة…" : status}
    </span>
  );
}

/** مركز تشغيل الفاتورة الإلكترونية: رفع فواتير البيع + الإيصالات + استيراد مشتريات المنظومة + الإعداد. */
export default function Eta() {
  const [tab, setTab] = useState<Tab>("queue");
  const cfg = useFetch(() => api.get<any>("/eta/config"), "eta-cfg");
  const subs = useFetch(() => api.get<EtaSubmission[]>("/eta/submissions?limit=100"), "eta-subs");
  const queue = useFetch(() => api.get<{ pending: any[]; sent: any[] }>("/eta/queue"), "eta-queue");
  const receipts = useFetch(() => api.get<{ pending: any[]; sent: any[] }>("/eta/queue?type=R"), "eta-receipts");
  const archive = useFetch(() => api.get<any[]>("/eta/archive?limit=200"), "eta-archive");
  const incoming = useFetch(() => api.get<any[]>("/eta/incoming"), "eta-incoming");
  const warehouses = useFetch(() => api.get<{ id: number; name: string }[]>("/warehouses?limit=200"), "eta-whs");
  const { busy, error, run } = useAction();
  const prog = useImportProgress();
  const [saved, setSaved] = useState<string | null>(null);
  const [csr, setCsr] = useState<string | null>(null);
  const [selected, setSelected] = useState<Record<number, boolean>>({});
  const [incomingWh, setIncomingWh] = useState("");
  const [importChecking, setImportChecking] = useState(false);
  const [importApplying, setImportApplying] = useState(false);
  const [pendingImport, setPendingImport] = useState<{ file: File; reply: EtaImportReply } | null>(null);

  // استيراد فواتير الموردين: فحص الملف أولًا (معاينة بلا تسجيل) ثم الرفع بعد التأكيد
  const checkIncomingFile = async (file: File) => {
    setImportChecking(true);
    try {
      const res = await prog.runJob<EtaImportReply>({
        path: "/eta/incoming/import/jobs",
        fields: { preview: true },
        file,
        poll: (id) => `/eta/incoming/import/jobs/${id}`,
      });
      prog.reset();
      if (res) setPendingImport({ file, reply: res });
    } catch (e) { prog.reset(); toast((e as Error).message, "error"); }
    finally { setImportChecking(false); }
  };

  const confirmIncoming = async () => {
    if (!pendingImport) return;
    setImportApplying(true);
    try {
      const res = await prog.runJob<EtaImportReply>({
        path: "/eta/incoming/import/jobs",
        fields: { preview: false },
        file: pendingImport.file,
        poll: (id) => `/eta/incoming/import/jobs/${id}`,
        rowsHint: pendingImport.reply.rows,
      });
      prog.reset();
      if (!res) return;
      toast(
        `اكتمل الاستيراد: ${num(res.imported)} فاتورة` +
        (res.duplicates ? ` · تخطي ${num(res.duplicates)} مكررة` : "") +
        (res.errors.length ? ` · ${num(res.errors.length)} خطأ` : ""),
      );
      setPendingImport(null);
      incoming.reload();
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setImportApplying(false); }
  };

  const reloadOps = () => { queue.reload(); receipts.reload(); archive.reload(); subs.reload(); incoming.reload(); };
  const submitSelected = async () => {
    const ids = Object.entries(selected).filter(([, v]) => v).map(([k]) => Number(k));
    if (!ids.length) { toast("حدّد فاتورة واحدة على الأقل"); return; }
    if (!confirm(`إرسال ${ids.length} فاتورة للمنظومة؟`)) return;
    void run(async () => {
      let okCount = 0;
      for (const id of ids) {
        try { await api.post(`/eta/submit/${id}`, {}); okCount++; } catch { /* التفاصيل في السجل */ }
      }
      toast(`أُرسل ${okCount} من ${ids.length} — التفاصيل في تبويب الحالات`);
      setSelected({});
      reloadOps();
    });
  };
  const submitPendingAll = async () => {
    if (!confirm("إرسال كل الفواتير غير المرسلة (دفعة واحدة حتى 100)؟")) return;
    void run(async () => {
      const r: any = await api.post("/eta/submit-pending", {});
      toast(r?.submitted ? `أُرسل ${r.submitted} — ${JSON.stringify(r.statuses)}` : (r?.detail || "لا جديد"));
      reloadOps();
    });
  };
  const refreshAll = async () => {
    void run(async () => {
      const r: any = await api.post("/eta/refresh-all", {});
      toast(`فُحص ${r?.checked ?? 0} إرسال قيد الانتظار — حُسم ${r?.updated?.length ?? 0}`);
      reloadOps();
    });
  };
  const submitReceiptOne = async (orderId: number) => {
    void run(async () => {
      const r: any = await api.post(`/eta/submit-receipt/${orderId}`, {});
      toast(r?.status === "valid" ? "قُبل الإيصال ✓" : `الحالة: ${r?.status}`);
      reloadOps();
    });
  };
  const submitReceiptsBulk = async () => {
    if (!confirm("إرسال كل الإيصالات المؤكدة غير المرسلة (دفعة واحدة حتى 100)؟")) return;
    void run(async () => {
      const r: any = await api.post("/eta/submit-receipts-pending", {});
      toast(r?.submitted ? `أُرسل ${r.submitted} إيصال — ${JSON.stringify(r.statuses)}` : (r?.detail || "لا إيصالات جديدة"));
      reloadOps();
    });
  };
  const downloadQr = async (submissionId: number) => {
    const blob = await fetchBlob(`/eta/submissions/${submissionId}/qr.png`);
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = `receipt-qr-${submissionId}.png`; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  };
  const archiveRun = async () => {
    if (!confirm("أرشفة كل المستندات الجاهزة (المقبولة صادرًا + الواردة)؟")) return;
    void run(async () => {
      const r: any = await api.post("/eta/archive/run", {});
      toast(r?.detail ? (r.detail as string) : `أُرشف ${r?.archived ?? 0} · قيد الانتظار ${r?.pending ?? 0}`);
      reloadOps();
    });
  };
  const downloadArchiveXml = async (id: number) => {
    const blob = await fetchBlob(`/eta/archive/${id}/xml`);
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = `eta-archive-${id}.xml`; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  };
  const refreshOne = (id: number) => {
    void run(async () => { await api.post(`/eta/refresh/${id}`, {}); reloadOps(); });
  };
  const incomingSync = () => {
    void run(async () => {
      const r: any = await api.post("/eta/incoming/sync", {});
      toast(`فواتير مشتريات جديدة: ${r?.new ?? 0}`);
      incoming.reload();
    });
  };
  const createPO = async (id: number) => {
    if (!incomingWh) { toast("اختر مخزن الاستلام أولًا (أعلى الجدول)"); return; }
    void run(async () => {
      const r: any = await api.post(`/eta/incoming/${id}/create-po`, { warehouse_id: Number(incomingWh) });
      toast(`أُنشئت مسودة أمر شراء #${r?.purchase_order_id} — استلمها من أوامر الشراء`);
      incoming.reload();
    });
  };

  const pending = queue.data?.pending ?? [];
  const incomingRows = incoming.data ?? [];

  return (
    <>
      <PageHeader title="الفاتورة الإلكترونية (ETA)" />
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 14, borderBottom: "1px solid var(--border)", paddingBottom: 8 }}>
        {([
          ["queue", "📤 فواتير البيع"],
          ["statuses", "🔄 الحالات والسجل"],
          ["archive", "🗄️ الأرشيف"],
          ["incoming", "📥 مشتريات واردة"],
          ["settings", "⚙️ الإعداد"],
        ] as [Tab, string][]).map(([key, label]) => (
          <button key={key} type="button" className={`btn btn-sm ${tab === key ? "btn-primary" : ""}`} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </div>
      <Alert>{error}</Alert>

      {/* ============================ 1) طابور فواتير البيع ============================ */}
      {tab === "queue" && (
        <>
          <div className="card card-pad" style={{ marginBottom: 16 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
              <h3 style={{ margin: 0 }}>📤 فواتير مؤكدة بانتظار الرفع ({pending.length})</h3>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                <button className="btn btn-sm btn-primary" disabled={busy || !Object.values(selected).some(Boolean)} onClick={submitSelected}>
                  إرسال المحدد ({Object.values(selected).filter(Boolean).length})
                </button>
                <button className="btn btn-sm" disabled={busy} onClick={submitPendingAll}>⚡ إرسال الكل (دفعة)</button>
                <button className="btn btn-sm" title="بيانات الفواتير المعلقة بترتيب حقول منظومة الضرائب — انسخها إلى القالب الرسمي المنزّل من بوابة invoicing.eta.gov.eg ثم ارفعها من هناك"
                  onClick={() => void run(async () => {
                    const blob = await fetchBlob("/eta/export-template", { method: "POST", body: JSON.stringify({ order_ids: [] }) });
                    const url = URL.createObjectURL(blob);
                    const a = document.createElement("a");
                    a.href = url; a.download = "eta-manual-upload-data.xlsx"; a.click();
                    setTimeout(() => URL.revokeObjectURL(url), 5000);
                  })}>⬇️ بيانات الرفع اليدوي</button>
                <button className="btn btn-sm" title="بعد رفعها يدويًا من البوابة — امنع تكرار إرسالها عبر الـ API"
                  onClick={async () => {
                    const ids = Object.entries(selected).filter(([, v]) => v).map(([k]) => Number(k));
                    if (!ids.length) { toast("حدّد الفواتير المرفوعة خارجيًا"); return; }
                    const reference = prompt("مرجع الرفع الخارجي (رقم من البوابة إن وجد):", "") ?? "";
                    void run(async () => {
                      const r: any = await api.post("/eta/mark-external", { order_ids: ids, reference });
                      toast(`وُسمت ${r?.marked ?? 0} فاتورة كمرفوعة خارجيًا`);
                      setSelected({});
                      reloadOps();
                    });
                  }}>🏷️ مرفوعة خارجيًا</button>
              </div>
            </div>
            <Alert>{queue.error}</Alert>
            {queue.loading ? <Loading /> : pending.length ? (
              <div className="table-wrap">
                <table>
                  <thead><tr><th></th><th>#</th><th>العميل</th><th className="num">الإجمالي (ج.م)</th><th>أجنبي</th><th></th></tr></thead>
                  <tbody>
                    {pending.map((r) => (
                      <tr key={r.order_id}>
                        <td><input type="checkbox" checked={!!selected[r.order_id]} onChange={(e) => setSelected({ ...selected, [r.order_id]: e.target.checked })} /></td>
                        <td dir="ltr">{r.internal_id}</td>
                        <td>{r.party_name}</td>
                        <td className="num">{money(r.total_amount)}</td>
                        <td>{r.currency_code ? `${money(r.foreign_total)} ${r.currency_code}` : "—"}</td>
                        <td><button className="btn btn-sm" onClick={() => submitSelected === undefined ? undefined : run(async () => { await api.post(`/eta/submit/${r.order_id}`, {}); reloadOps(); })}>إرسال</button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <Empty>لا فواتير بانتظار الرفع 🎉</Empty>}
          </div>

          <div className="card card-pad">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
              <h3 style={{ margin: 0 }}>🧾 إيصالات البيع (R) — نقاط البيع B2C</h3>
              <button className="btn btn-sm btn-primary" disabled={busy || !(receipts.data?.pending ?? []).length}
                onClick={submitReceiptsBulk}>⚡ إرسال كل الإيصالات (دفعة)</button>
            </div>
            <p style={{ fontSize: 13, color: "var(--muted,#64748b)", margin: "0 0 10px" }}>
              مبيعات النقاط لعملاء بلا رقم ضريبي تُرسل كإيصالات (R) — في الإنتاج تتطلب توقيع جهاز مسجل، وتعمل الآن في بيئة التجربة.
            </p>
            <Alert>{receipts.error}</Alert>
            {receipts.loading ? <Loading /> : (receipts.data?.pending ?? []).length ? (
              <div className="table-wrap">
                <table>
                  <thead><tr><th>#</th><th>العميل</th><th className="num">الإجمالي</th><th></th></tr></thead>
                  <tbody>
                    {(receipts.data?.pending ?? []).slice(0, 30).map((r) => (
                      <tr key={r.order_id}>
                        <td dir="ltr">{r.internal_id}</td>
                        <td>{r.party_name}</td>
                        <td className="num">{money(r.total_amount)}</td>
                        <td><button className="btn btn-sm" disabled={busy} onClick={() => submitReceiptOne(r.order_id)}>إرسال إيصال</button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <Empty>لا إيصالات بانتظار الرفع 🎉</Empty>}
            {(receipts.data?.sent ?? []).length ? (
              <div className="table-wrap" style={{ marginTop: 12 }}>
                <table>
                  <thead><tr><th>#</th><th>العميل</th><th className="num">الإجمالي</th><th>المنظومة</th><th>QR للطباعة</th></tr></thead>
                  <tbody>
                    {(receipts.data?.sent ?? []).slice(0, 30).map((r) => (
                      <tr key={r.order_id}>
                        <td dir="ltr">{r.internal_id}</td>
                        <td>{r.party_name}</td>
                        <td className="num">{money(r.total_amount)}</td>
                        <td><StatusBadge status={r.status} /></td>
                        <td>{r.submission_id ? (
                          <button className="btn btn-sm" title="حمّل QR وطبعته على فاتورة الكاشير"
                            onClick={() => void run(() => downloadQr(r.submission_id))}>▣ QR</button>
                        ) : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : null}
          </div>
        </>
      )}

      {/* ============================ 2) الحالات والسجل ============================ */}
      {tab === "statuses" && (
        <div className="card card-pad">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
            <h3 style={{ margin: 0 }}>🔄 حالات الفواتير على المنظومة</h3>
            <button className="btn btn-primary" disabled={busy} onClick={refreshAll}>🔄 تحديث كل الحالات</button>
          </div>
          <Alert>{subs.error}</Alert>
          {subs.loading ? <Loading /> : (subs.data ?? []).length ? (
            <div className="table-wrap">
              <table>
                <thead><tr><th>#</th><th>المستند</th><th>النوع</th><th>الحالة</th><th>Long ID</th><th>آخر فحص</th><th>أخطاء</th><th></th></tr></thead>
                <tbody>
                  {(subs.data ?? []).map((s) => (
                    <tr key={s.id}>
                      <td>{s.id}</td>
                      <td dir="ltr">{s.internal_id}</td>
                      <td>{s.document_type === "R" ? "إيصال R" : s.document_type === "C" ? "إشعار دائن C" : "فاتورة I"}</td>
                      <td><StatusBadge status={s.status} /></td>
                      <td dir="ltr">{s.eta_long_id ?? "—"}</td>
                      <td dir="ltr">{s.status_checked_at?.slice(0, 16).replace("T", " ") ?? "—"}</td>
                      <td style={{ maxWidth: 220, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={s.errors ? JSON.stringify(s.errors) : ""}>
                        {s.errors ? JSON.stringify(s.errors) : "—"}
                      </td>
                      <td><button className="btn btn-sm" onClick={() => refreshOne(s.id)} disabled={busy}>فحص</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <Empty>لا إرسالات بعد</Empty>}
        </div>
      )}

      {/* ============================ 3) الأرشيف ============================ */}
      {tab === "archive" && (
        <div className="card card-pad">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
            <h3 style={{ margin: 0 }}>🗄️ سجل الأرشفة الإلكترونية (e-Archiving)</h3>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <button className="btn btn-sm btn-primary" disabled={busy} onClick={archiveRun}>🗄️ أرشفة كل الجاهز</button>
            </div>
          </div>
          <p style={{ fontSize: 13, color: "var(--muted,#64748b)", margin: "0 0 10px" }}>
            أرشفة المستندات المقبولة (فواتير · إشعارات · إيصالات) وفواتير المشتريات الواردة بصيغة XML —
            في بيئة التجربة تُؤرشف فورًا، وعند تسجيل خدمة الأرشفة تُرسل تلقائيًا للمنظومة.
          </p>
          <Alert>{archive.error}</Alert>
          {archive.loading ? <Loading /> : (archive.data ?? []).length ? (
            <div className="table-wrap">
              <table>
                <thead><tr><th>#</th><th>المصدر</th><th>النوع</th><th>المستند</th><th className="num">الإجمالي</th><th>الحالة</th><th>تاريخ الأرشفة</th><th></th></tr></thead>
                <tbody>
                  {(archive.data ?? []).map((a) => (
                    <tr key={a.id}>
                      <td>{a.id}</td>
                      <td>{a.source === "incoming" ? "📥 وارد" : "📤 صادر"}</td>
                      <td>{a.document_type === "R" ? "إيصال R" : a.document_type === "C" ? "إشعار C" : "فاتورة I"}</td>
                      <td dir="ltr">{a.internal_id}</td>
                      <td className="num">{money(a.total_amount)}</td>
                      <td><StatusBadge status={a.status} /></td>
                      <td dir="ltr">{a.archived_at?.slice(0, 16).replace("T", " ") ?? "—"}</td>
                      <td><button className="btn btn-sm" title="تنزيل XML المستند المؤرشف"
                        onClick={() => void run(() => downloadArchiveXml(a.id))}>⬇ XML</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <Empty>لا مستندات مؤرشفة بعد — اضغط «أرشفة كل الجاهز»</Empty>}
        </div>
      )}

      {/* ============================ 4) مشتريات واردة ============================ */}
      {tab === "incoming" && (
        <div className="card card-pad">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
            <h3 style={{ margin: 0 }}>📥 فواتير المشتريات الواردة من المنظومة</h3>
            <button className="btn btn-primary" disabled={busy} onClick={incomingSync}>⬇️ مزامنة الوارد الجديد</button>
            <label className="btn btn-sm" style={{ cursor: importChecking ? "wait" : "pointer", opacity: importChecking ? 0.7 : 1 }} title="استيراد فواتير موردين من Excel/CSV (احتياطي) — فحص ومراجعة قبل الرفع">
              {importChecking ? "… جارٍ الفحص" : "⬆️ استيراد إكسل"}
              <input type="file" accept=".xlsx,.csv" style={{ display: "none" }} disabled={importChecking} onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) void checkIncomingFile(file);
              }} />
            </label>
          </div>
          <ImportProgress state={prog.state} onCancel={prog.cancel} />
          {pendingImport && (
            <Modal title="مراجعة فواتير الموردين قبل الرفع" onClose={() => setPendingImport(null)}>
              <p style={{ marginTop: 0, color: "var(--muted, #6B778A)", fontSize: 13 }}>
                الملف: <b dir="ltr">{pendingImport.file.name}</b> — فحص بدون تسجيل، الرفع الفعلي يتم بعد تأكيدك.
              </p>
              <div style={{ display: "flex", gap: 10, margin: "14px 0" }}>
                <div style={{ flex: 1, padding: 12, borderRadius: 10, background: "#e8f5e9", color: "#1b5e20", textAlign: "center" }}>
                  <div style={{ fontSize: 26, fontWeight: 700 }}>{num(pendingImport.reply.will_create ?? pendingImport.reply.imported)}</div>
                  <div style={{ fontSize: 12 }}>فاتورة سليمة ستُضاف</div>
                </div>
                <div style={{ flex: 1, padding: 12, borderRadius: 10, background: pendingImport.reply.duplicates > 0 ? "#fff8f1" : "#efeef4", color: pendingImport.reply.duplicates > 0 ? "#8a5a00" : "#555", textAlign: "center" }}>
                  <div style={{ fontSize: 26, fontWeight: 700 }}>{num(pendingImport.reply.duplicates)}</div>
                  <div style={{ fontSize: 12 }}>مكررة ستُتخطى</div>
                </div>
                <div style={{ flex: 1, padding: 12, borderRadius: 10, background: pendingImport.reply.errors.length ? "#fdecea" : "#efeef4", color: pendingImport.reply.errors.length ? "#93321b" : "#555", textAlign: "center" }}>
                  <div style={{ fontSize: 26, fontWeight: 700 }}>{num(pendingImport.reply.errors.length)}</div>
                  <div style={{ fontSize: 12 }}>خطأ</div>
                </div>
              </div>
              {pendingImport.reply.sample?.length ? (
                <div className="table-wrap" style={{ maxHeight: 180, overflowY: "auto", border: "1px solid var(--border, #e2e8f0)", borderRadius: 8, marginBottom: 12 }}>
                  <table style={{ fontSize: 12.5 }}>
                    <thead><tr><th>السطر</th><th>المورد</th><th>رقم فاتورته</th><th className="num">البنود</th><th className="num">الإجمالي</th><th>النتيجة</th></tr></thead>
                    <tbody>
                      {pendingImport.reply.sample.map((r, i) => (
                        <tr key={i}>
                          <td dir="ltr">{r.row}</td>
                          <td>{r.issuer}</td>
                          <td dir="ltr">{r.internal_id}</td>
                          <td className="num">{num(r.lines)}</td>
                          <td className="num">{money(r.total)}</td>
                          <td>{r.result}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}
              {(pendingImport.reply.errors.length > 0 || (pendingImport.reply.duplicate_notes ?? []).length > 0) && (
                <ul dir="rtl" style={{ maxHeight: 140, overflowY: "auto", margin: "0 0 14px", paddingRight: 18, fontSize: 13, color: "#93321b" }}>
                  {(pendingImport.reply.duplicate_notes ?? []).slice(0, 10).map((err, i) => <li key={`d${i}`}>⚠️ {err}</li>)}
                  {pendingImport.reply.errors.slice(0, 10).map((err, i) => <li key={i}>{err}</li>)}
                  {pendingImport.reply.errors.length + (pendingImport.reply.duplicate_notes ?? []).length > 10 && (
                    <li>… ({num(pendingImport.reply.errors.length + (pendingImport.reply.duplicate_notes ?? []).length - 10)} أخرى)</li>
                  )}
                </ul>
              )}
              <div style={{ display: "flex", gap: 8 }}>
                <button className="btn btn-primary" disabled={importApplying || !(pendingImport.reply.will_create ?? pendingImport.reply.imported)} onClick={() => void confirmIncoming()} style={{ flex: 1 }}>
                  {importApplying ? "… جارٍ الرفع" : `تأكيد الرفع (${num(pendingImport.reply.will_create ?? pendingImport.reply.imported)} فاتورة)`}
                </button>
                <button className="btn" disabled={importApplying} onClick={() => setPendingImport(null)}>إلغاء</button>
              </div>
            </Modal>
          )}
          <div style={{ display: "flex", gap: 8, alignItems: "end", marginBottom: 10, flexWrap: "wrap" }}>
            <Field label="مخزن الاستلام عند التحويل">
              <select value={incomingWh} onChange={(e) => setIncomingWh(e.target.value)} style={{ minWidth: 220 }}>
                <option value="">— اختر المخزن —</option>
                {(warehouses.data ?? []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
              </select>
            </Field>
          </div>
          <Alert>{incoming.error}</Alert>
          {incoming.loading ? <Loading /> : incomingRows.length ? (
            <div className="table-wrap">
              <table>
                <thead><tr><th>المورد</th><th>رقمها عنده</th><th className="num">الإجمالي</th><th className="num">البنود</th><th>الحالة</th><th></th></tr></thead>
                <tbody>
                  {incomingRows.map((r) => (
                    <tr key={r.id}>
                      <td>{r.issuer_name}<div dir="ltr" style={{ fontSize: 11, color: "var(--muted,#64748b)" }}>{r.issuer_tin ?? "—"}</div></td>
                      <td dir="ltr">{r.internal_id ?? "—"}</td>
                      <td className="num">{money(r.total_amount)}</td>
                      <td className="num">{r.lines.length}</td>
                      <td>{r.status === "new" ? "جديدة" : r.status === "imported" ? `محوّلة → PO#${r.purchase_order_id}` : "متجاهلة"}</td>
                      <td>
                        {r.status === "new" && (
                          <button className="btn btn-sm btn-primary" disabled={busy} onClick={() => createPO(r.id)}>إنشاء مسودة أمر شراء</button>
                        )}
                        {r.purchase_order_id && <a className="btn btn-sm" href="/purchase-orders" style={{ textDecoration: "none" }}>الأوامر</a>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <Empty>لا فواتير واردة — اضغط «مزامنة» لسحب الجديد من المنظومة</Empty>}
        </div>
      )}

      {/* ============================ 5) الإعداد ============================ */}
      {tab === "settings" && (
        <>
          <EtaSettings
            cfg={cfg} busy={busy} run={run} saved={saved} setSaved={setSaved} csr={csr} setCsr={setCsr}
          />
          <EtaDevices busy={busy} run={run} />
        </>
      )}
    </>
  );
}

function EtaSettings({ cfg, busy, run, saved, setSaved, csr, setCsr }: {
  cfg: { data: any; error: string | null; loading: boolean; reload: () => void };
  busy: boolean; run: (fn: () => Promise<void>) => void;
  saved: string | null; setSaved: (v: string | null) => void;
  csr: string | null; setCsr: (v: string | null) => void;
}) {
  const [f, setF] = useState<{
    enabled: boolean; env: string; tin: string; client_id: string; client_secret: string;
    activity_code: string; governate: string; region_city: string; street: string; building_number: string;
  } | null>(null);
  const form = f ?? {
    enabled: cfg.data?.enabled ?? false,
    env: cfg.data?.env ?? "mock",
    tin: cfg.data?.tin ?? "",
    client_id: cfg.data?.client_id ?? "",
    client_secret: "",
    activity_code: cfg.data?.activity_code ?? "4690",
    governate: cfg.data?.address?.governate ?? "",
    region_city: cfg.data?.address?.region_city ?? "",
    street: cfg.data?.address?.street ?? "",
    building_number: cfg.data?.address?.building_number ?? "",
  };
  const set = (k: keyof typeof form, v: string | boolean) => setF({ ...form, [k]: v } as typeof form);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      const body: any = {
        enabled: form.enabled, env: form.env, tin: form.tin, client_id: form.client_id, activity_code: form.activity_code,
        address: { governate: form.governate, region_city: form.region_city, street: form.street, building_number: form.building_number },
      };
      if (form.client_secret.trim()) body.client_secret = form.client_secret.trim();
      await api.put("/eta/config", body);
      setF(null);
      setSaved("تم حفظ الإعداد");
      cfg.reload();
    });
  };

  return (
    <div className="card card-pad">
      <h3 style={{ marginTop: 0 }}>⚙️ إعداد المنظومة</h3>
      <Alert>{cfg.error}</Alert>
      {cfg.data && <div role="status" style={{ marginBottom: 12 }}>
        {cfg.data.env === "mock" && <p>المحاكاة محلية ولا تُرسل مستندات للضرائب.</p>}
        {cfg.data.missing_setup?.length > 0
          ? <p>ينقص الإعداد المحفوظ قبل اختبار الاتصال: {cfg.data.missing_setup.join("، ")}</p>
          : <p>حقول الاتصال مكتملة. اختبر الاتصال للتحقق من التوقيع وبيانات الدخول.</p>}
      </div>}
      {saved && <Alert kind="info">{saved}</Alert>}
      {cfg.loading ? <Loading /> : (
        <form onSubmit={submit}>
          <div className="form-grid">
            <Field label="التفعيل">
              <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <input type="checkbox" checked={form.enabled} onChange={(e) => set("enabled", e.target.checked)} />
                مفعّلة لهذه الشركة
              </label>
            </Field>
            <Field label="البيئة" hint="mock: تجربة بلا شبكة · sandbox: بيئة المنظومة التجريبية · prod: الإنتاج">
              <select value={form.env} onChange={(e) => set("env", e.target.value)}>
                <option value="mock">mock (تجربة محلية)</option>
                <option value="sandbox">sandbox (تجريبية)</option>
                <option value="prod">prod (إنتاج)</option>
              </select>
            </Field>
            <Field label="الرقم الضريبي (TIN)">
              <input dir="ltr" value={form.tin} onChange={(e) => set("tin", e.target.value)} placeholder="مثال: 300000000000003" />
            </Field>
            <Field label="كود النشاط">
              <input dir="ltr" value={form.activity_code} onChange={(e) => set("activity_code", e.target.value)} />
            </Field>
            <Field label="المحافظة" hint="مطلوب في sandbox/prod — المنظومة ترفض العناوين الناقصة">
              <input value={form.governate} onChange={(e) => set("governate", e.target.value)} />
            </Field>
            <Field label="المدينة / المنطقة"><input value={form.region_city} onChange={(e) => set("region_city", e.target.value)} /></Field>
            <Field label="الشارع"><input value={form.street} onChange={(e) => set("street", e.target.value)} /></Field>
            <Field label="رقم العقار"><input dir="ltr" value={form.building_number} onChange={(e) => set("building_number", e.target.value)} /></Field>
            <Field label="Client ID" hint="من بوابة المنظومة بعد تسجيل الحل">
              <input dir="ltr" value={form.client_id} onChange={(e) => set("client_id", e.target.value)} />
            </Field>
            <Field label="Client Secret" hint={cfg.data?.client_secret_masked ? `محفوظ (${cfg.data.client_secret_masked}) — اتركه فارغًا للإبقاء` : "يُكتب مرة واحدة ولا يُعرض"}>
              <input dir="ltr" type="password" value={form.client_secret} onChange={(e) => set("client_secret", e.target.value)} placeholder={cfg.data?.has_client_secret ? "••••••••" : ""} />
            </Field>
          </div>
          <div className="form-actions" style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "..." : "حفظ"}</button>
            <button type="button" className="btn" onClick={() => {
              if (!confirm("توليد زوج مفاتيح + CSR للرقم الضريبي الحالي؟ (يستبدل أي مفتاح سابق)")) return;
              void run(async () => {
                const r: any = await api.post("/eta/config/generate-keys", {});
                setCsr(r?.csr ?? null);
                cfg.reload();
              });
            }} disabled={busy}>🔑 توليد مفاتيح + CSR</button>
            <button type="button" className="btn" onClick={() => {
              void run(async () => {
                const r: any = await api.post("/eta/config/test-connection", {});
                setSaved(r.env === "mock" ? "نجح اختبار التوقيع المحلي فقط" : `نجح الاتصال ببيئة ${r.env} واختبار التوقيع المحلي`);
                cfg.reload();
              });
            }} disabled={busy}>🔌 اختبار الاتصال</button>
          </div>
        </form>
      )}
      <div style={{ marginTop: 12, fontSize: 13, color: "var(--muted, #64748b)", lineHeight: 1.9 }}>
        <b>خطوات ما بعد تسجيل الشركة في المنظومة:</b>
        <ol style={{ margin: "6px 0 0", paddingRight: 18 }}>
          <li>أدخل الرقم الضريبي ثم اضغط «توليد مفاتيح + CSR» واحتفظ بملف الـ CSR الناتج.</li>
          <li>ارفع الـ CSR في بوابة المنظومة عند تسجيل الحل واحصل على Client ID/Secret.</li>
          <li>أدخل Client ID/Secret هنا، غيّر البيئة إلى sandbox وجرّب «اختبار الاتصال».</li>
          <li>أرسل فاتورة تجريبية من تبويب «فواتير البيع» وتحقق من حالتها، ثم بدّل إلى prod.</li>
        </ol>
      </div>
      {csr && (
        <div style={{ marginTop: 12 }}>
          <b>ملف الـ CSR (انسخه واحفظه للرفع في البوابة):</b>
          <textarea readOnly rows={6} dir="ltr" style={{ width: "100%", fontFamily: "monospace", fontSize: 11, marginTop: 6 }} value={csr} />
        </div>
      )}
    </div>
  );
}

/** أجهزة SDK المسجلة لتوقيع الإيصالات (R) — تسجيل بـ CSR · تفعيل بعد رفعه في البوابة · إلغاء. */
function EtaDevices({ busy, run }: { busy: boolean; run: (fn: () => Promise<void>) => void }) {
  const devices = useFetch(() => api.get<any[]>("/eta/devices"), "eta-devices");
  const [nd, setNd] = useState({ name: "", serial: "" });
  const [csr, setCsr] = useState<string | null>(null);

  const add = () =>
    void run(async () => {
      const r: any = await api.post("/eta/devices", nd);
      setNd({ name: "", serial: "" });
      setCsr(r?.csr ?? null);
      toast("سُجّل الجهاز — انسخ الـ CSR وارفعه في بوابة المنظومة ثم فعّل الجهاز هنا");
      devices.reload();
    });
  const act = (id: number, path: "activate" | "revoke") =>
    void run(async () => {
      await api.post(`/eta/devices/${id}/${path}`, {});
      toast(path === "activate" ? "تُفعّل الجهاز — إيصالات الكاشير ستُوقّع بمفاتيحه" : "أُلغي الجهاز — الإيصالات تعود لمفتاح الشركة");
      devices.reload();
    });
  const del = (id: number) =>
    void run(async () => {
      await api.del(`/eta/devices/${id}`);
      devices.reload();
    });
  const statusLabel = (s: string) =>
    s === "active" ? "مفعّل ✓" : s === "pending" ? "بانتظار التسجيل" : "ملغى";

  return (
    <div className="card card-pad" style={{ marginTop: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
        <h3 style={{ margin: 0 }}>🖥️ أجهزة توقيع الإيصالات (SDK المسجل)</h3>
      </div>
      <p style={{ fontSize: 13, color: "var(--muted,#64748b)", margin: "0 0 10px" }}>
        إيصالات نقاط البيع (R) تُوقّع بمفتاح الجهاز النشط حسب مواصفة المنظومة —
        سجّل الجهاز (يولّد CSR)، ارفع الـ CSR في بوابة المنظومة، ثم فعّله هنا.
      </p>
      <Alert>{devices.error}</Alert>
      {devices.loading ? <Loading /> : (devices.data ?? []).length ? (
        <div className="table-wrap">
          <table>
            <thead><tr><th>#</th><th>الاسم</th><th>الرقم التسلسلي</th><th>الحالة</th><th>CSR</th><th></th></tr></thead>
            <tbody>
              {(devices.data ?? []).map((d) => (
                <tr key={d.id}>
                  <td>{d.id}</td>
                  <td>{d.name}</td>
                  <td dir="ltr">{d.serial}</td>
                  <td><StatusBadge status={d.status === "active" ? "valid" : d.status === "pending" ? "submitted" : "invalid"} /> <span style={{ fontSize: 12 }}>{statusLabel(d.status)}</span></td>
                  <td>{d.csr ? <button className="btn-view" onClick={() => { setCsr(d.csr); }}>CSR</button> : "—"}</td>
                  <td>
                    {d.status === "pending" && <button className="btn btn-sm btn-primary" disabled={busy} onClick={() => act(d.id, "activate")}>تفعيل</button>}
                    {d.status === "active" && <button className="btn btn-sm" disabled={busy} onClick={() => act(d.id, "revoke")}>إلغاء</button>}
                    {d.status !== "active" && <button className="btn btn-sm" disabled={busy} onClick={() => del(d.id)}>حذف</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Empty>لا أجهزة مسجلة — سجّل جهاز الكاشير لتوقيع الإيصالات</Empty>}
      <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
        <input placeholder="اسم الجهاز (كاشير 1)" value={nd.name} onChange={(e) => setNd({ ...nd, name: e.target.value })} style={{ flex: 1, minWidth: 160 }} />
        <input dir="ltr" placeholder="الرقم التسلسلي DEV-001" value={nd.serial} onChange={(e) => setNd({ ...nd, serial: e.target.value })} style={{ width: 200 }} />
        <button className="btn btn-primary" disabled={busy || !nd.name.trim() || !nd.serial.trim()} onClick={add}>+ تسجيل جهاز</button>
      </div>
      {csr && (
        <div style={{ marginTop: 12 }}>
          <b>ملف CSR الجهاز (ارفعه في بوابة المنظومة):</b>
          <textarea readOnly rows={6} dir="ltr" style={{ width: "100%", fontFamily: "monospace", fontSize: 11, marginTop: 6 }} value={csr} />
        </div>
      )}
    </div>
  );
}
