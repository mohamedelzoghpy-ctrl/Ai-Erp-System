/** نافذة استيراد العملاء المحتملين من Excel — معاينة وتنفيذ عبر مهام الاستيراد (مقسّم من Crm.tsx). */
import { useRef } from "react";
import { useI18n } from "../../i18n";
import { money } from "../../format";
import { Alert, Loading, Modal } from "../../ui";
import { ImportProgress, useImportProgress } from "../../importProgress";
import type { ImportPreview, ImportResult } from "./shared";

/** استيراد عملاء محتملين من Excel: اختيار ملف + معاينة التكرارات + التنفيذ الفعلي. */
export function LeadImportModal({ error, importBusy, importPreview, importResult, importProg, onClose, setImportPreview, setImportResult, setImportBusy, onError, onDone }: {
  error: string | null;
  importBusy: boolean;
  importPreview: ImportPreview | null;
  importResult: ImportResult | null;
  importProg: ReturnType<typeof useImportProgress>;
  onClose: () => void;
  setImportPreview: (v: ImportPreview | null) => void;
  setImportResult: (v: ImportResult | null) => void;
  setImportBusy: (v: boolean) => void;
  onError: (msg: string) => void;
  onDone: () => void;
}) {
  const { t } = useI18n();
  const importPreviewFile = useRef<File | null>(null);
  return (
    <Modal title={`📥 ${t("استيراد عملاء محتملين من Excel")}`} onClose={onClose} wide>
      <Alert>{error}</Alert>
      {importResult && (
        <div className="hint" style={{ marginBottom: 10 }}>
          ✅ {t("أُنشئ")} {importResult.created} {t("قائد")}
          {importResult.skipped.length ? ` — ${t("تخطي")} ${importResult.skipped.length} ${t("مكرر")}` : ""}
          {importResult.errors.length ? ` — ${t("أخطاء")} ${importResult.errors.length}` : ""}
        </div>
      )}
      <p className="muted" style={{ fontSize: 13, margin: "0 0 10px" }}>
        {t("الأعمدة: الاسم*، الشركة، الهاتف، المصدر (توصية/سوشيال/هاتف/معرض/زائر)، القيمة المتوقعة، ملاحظات — الصف الأول عناوين. التكرارات برقم الهاتف تُتخطى تلقائيًا.")}
      </p>
      <input type="file" accept=".xlsx" onChange={(e) => {
        const file = (e.target as HTMLInputElement).files?.[0];
        if (!file) return;
        setImportBusy(true);
        void (async () => {
          try {
            importPreviewFile.current = file;
            const res = await importProg.runJob<{ planned: any[]; errors: any[]; duplicates: number }>({
              path: "/crm/leads/import/jobs",
              fields: { preview: true },
              file,
              poll: (id) => `/crm/leads/import/jobs/${id}`,
            });
            importProg.reset();
            if (res) setImportPreview(res);
          } catch (err) {
            onError((err as Error).message);
          } finally {
            setImportBusy(false);
          }
        })();
      }} />
      <ImportProgress state={importProg.state} onCancel={importProg.cancel} />
      {importBusy && <Loading />}
      {importPreview && (
        <div className="table-wrap" style={{ marginTop: 10 }}>
          <table>
            <thead><tr><th>#</th><th>{t("الاسم")}</th><th>{t("الهاتف")}</th><th className="num">{t("القيمة")}</th><th>{t("ملاحظة")}</th></tr></thead>
            <tbody>
              {importPreview.planned.map((p) => (
                <tr key={p.row} style={p.duplicate ? { background: "#fee4e2" } : undefined}>
                  <td>{p.row}</td>
                  <td>{p.name}</td>
                  <td dir="ltr">{p.phone ?? "—"}</td>
                  <td className="num">{money(p.expected_value)}</td>
                  <td>{p.duplicate ? t("⚠️ تكرار — سيُتخطى") : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {importPreview.errors.length > 0 && (
            <div style={{ color: "#b42318", fontSize: 12, padding: 6 }}>
              {importPreview.errors.map((e: any) => `صف ${e.row}: ${e.error}`).join(" · ")}
            </div>
          )}
        </div>
      )}
      <div className="form-actions" style={{ marginTop: 12 }}>
        <button
          className="btn btn-primary"
          disabled={!importPreview || importBusy}
          onClick={() => {
            void (async () => {
              setImportBusy(true);
              try {
                if (!importPreviewFile.current) return;
                const res = await importProg.runJob<{ created: number; skipped: any[]; errors: any[] }>({
                  path: "/crm/leads/import/jobs",
                  fields: { preview: false },
                  file: importPreviewFile.current,
                  poll: (id) => `/crm/leads/import/jobs/${id}`,
                });
                importProg.reset();
                if (!res) return;
                setImportResult(res);
                setImportPreview(null);
                onDone();
              } catch (err) {
                onError((err as Error).message);
              } finally {
                setImportBusy(false);
              }
            })();
          }}
        >
          {importBusy ? t("جارٍ الاستيراد…") : t("استيراد الآن")}
        </button>
        <button className="btn" onClick={onClose}>{t("إغلاق")}</button>
      </div>
    </Modal>
  );
}
