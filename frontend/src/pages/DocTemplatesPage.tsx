/** نماذج المستندات (admin.doctemplates): إنشاء أشكال طباعة جاهزة لكل نوع مستند
 *  (بيع/عرض/شراء/مرتجعان/تحويل) + ربط كل نموذج بمستخدمين + معاينة PDF حية داخل نافذة
 *  تُرسم عبر pdf.js (canvas) — تعمل في أي متصفح حتى بلا عارض PDF مدمج.
 *  عند الطباعة الفعلية يحل الخادم نموذج المستخدم: تفضيله ← افتراضي الشركة ← المدمج. */
import { useEffect, useRef, useState } from "react";
import { api, fetchBlob } from "../api";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import { dateTime } from "../format";
import { useI18n } from "../i18n";
import { useAction, useFetch } from "../hooks";
import type { DocTemplateAssignmentRow, DocTemplateEntry, DocTypesResponse } from "../types";
import { Alert, Empty, Field, Loading, Modal, PageHeader } from "../ui";

const LAYOUT_CARD: Record<string, { title: string; desc: string }> = {
  classic: { title: "🏛 كلاسيكي رسمي", desc: "ترويسة كاملة وجداول بإطارات — للفواتير الرسمية" },
  modern: { title: "🎨 حديث ملون", desc: "شريط بلون الهوية وجداول نظيفة وإجمالي بارز" },
  compact: { title: "📄 مصغر اقتصادي", desc: "خطوط أصغر وصفوف مضغوطة — للطباعة الكثيرة" },
};

interface EditorState {
  id: number | null;
  doc_type: string;
  name: string;
  layout: string;
  header_note: string;
  footer_note: string;
  show_signature: boolean;
  accent: string;
}

const EMPTY_EDITOR = (docType: string): EditorState => ({
  id: null, doc_type: docType, name: "", layout: "classic",
  header_note: "", footer_note: "", show_signature: false, accent: "#1f6feb",
});

export default function DocTemplatesPage() {
  const { t } = useI18n();
  const meta = useFetch<DocTypesResponse>(() => api.get<DocTypesResponse>("/doc-templates/types"), "doc-types-meta");
  const [docType, setDocType] = useState("sales_invoice");
  const templates = useFetch<DocTemplateEntry[]>(
    () => api.get<DocTemplateEntry[]>(`/doc-templates?doc_type=${docType}`),
    `doc-templates-${docType}`,
  );
  const assignments = useFetch<DocTemplateAssignmentRow[]>(
    () => api.get<DocTemplateAssignmentRow[]>(`/doc-templates/assignments?doc_type=${docType}`),
    `doc-assign-${docType}`,
  );

  const [editor, setEditor] = useState<EditorState | null>(null);
  const [assignOpen, setAssignOpen] = useState(false);
  const [assignUserId, setAssignUserId] = useState<number | null>(null);
  const [assignTemplate, setAssignTemplate] = useState("");
  const { busy: saving, error: saveError, run: runSave } = useAction();
  const { busy: previewBusy, error: previewError, run: runPreview } = useAction();
  const [previewBlob, setPreviewBlob] = useState<Blob | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [renderError, setRenderError] = useState<string | null>(null);
  const canvasHostRef = useRef<HTMLDivElement | null>(null);

  const openPreview = (layout: string) => {
    setRenderError(null);
    runPreview(async () => {
      const blob = await fetchBlob(`/doc-templates/preview?doc_type=${docType}&layout=${layout}`);
      setPreviewBlob(blob); // البيانات الثنائية للرسم عبر pdf.js
      setPreviewUrl(URL.createObjectURL(blob)); // للطباعة عبر iframe مخفي
    });
  };
  const closePreview = () => {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setPreviewBlob(null);
    setPreviewUrl(null);
  };

  // رسم الـ PDF على canvas عبر pdf.js — تحميل من البيانات الثنائية مباشرة
  // (يتفادي فشل جلب blob: URL داخل الـ worker في بعض المتصفحات المدمجة)
  useEffect(() => {
    if (!previewBlob || !canvasHostRef.current) return;
    let cancelled = false;
    void (async () => {
      try {
        const pdfjs = await import("pdfjs-dist/build/pdf.min.mjs");
        // ?v=2 يكسر كاش المتصفح: نسخة الـ worker القديمة خُزنت (immutable) قبل إصلاح
        // MIME الخاص بـ .mjs — المعامل الجديد يجبر جلبًا جديدًا بالنوع الصحيح
        pdfjs.GlobalWorkerOptions.workerSrc = `${workerUrl}?v=2`;
        const data = await previewBlob.arrayBuffer();
        // disableFontFace: رسم مسارات الحروف من الخط المضمّن بدل fillText —
        // النص العربي مجهز مسبقًا (visual order) وتطبيق تشكيل المتصفح عليه يفسده
        const doc = await pdfjs.getDocument({ data, disableFontFace: true }).promise;
        const host = canvasHostRef.current;
        if (!host || cancelled) return;
        for (let p = 1; p <= doc.numPages; p++) {
          if (cancelled) return;
          const page = await doc.getPage(p);
          const viewport = page.getViewport({ scale: 1.4 });
          const canvas = document.createElement("canvas");
          canvas.width = viewport.width;
          canvas.height = viewport.height;
          canvas.style.maxWidth = "100%";
          canvas.style.height = "auto";
          canvas.style.display = "block";
          canvas.style.margin = "0 auto 12px";
          canvas.style.boxShadow = "0 1px 4px rgba(0,0,0,.18)";
          host.appendChild(canvas);
          await page.render({ canvas, canvasContext: canvas.getContext("2d") as CanvasRenderingContext2D, viewport }).promise;
        }
      } catch (e) {
        if (!cancelled) setRenderError(String((e as Error)?.message ?? e));
      }
    })();
    return () => { cancelled = true; };
  }, [previewBlob]);

  const afterSave = () => {
    templates.reload();
    assignments.reload();
  };

  const saveEditor = () => {
    if (!editor) return;
    if (!editor.name.trim()) return;
    runSave(async () => {
      const payload = {
        doc_type: editor.doc_type,
        name: editor.name.trim(),
        layout: editor.layout,
        config: {
          header_note: editor.header_note.trim() || null,
          footer_note: editor.footer_note.trim() || null,
          show_signature: editor.show_signature,
          accent: editor.accent || null,
        },
      };
      if (editor.id) await api.patch(`/doc-templates/${editor.id}`, payload);
      else await api.post("/doc-templates", payload);
      setEditor(null);
      afterSave();
    });
  };

  const setDefault = (tpl: DocTemplateEntry) => {
    runSave(async () => {
      await api.post(`/doc-templates/${tpl.id}/set-default`, {});
      afterSave();
    });
  };

  const removeTemplate = (tpl: DocTemplateEntry) => {
    if (!window.confirm(t("حذف النموذج؟ سيُفك ربطه بكل المستخدمين."))) return;
    runSave(async () => {
      await api.del(`/doc-templates/${tpl.id}`);
      afterSave();
    });
  };

  // (openPreview أعلاه حلّ محل الطباعة المخفية — المعاينة الآن نافذة مرئية تعمل في أي متصفح)

  const docTypes = Object.entries(meta.data?.doc_types ?? {});
  const layouts = Object.entries(meta.data?.layouts ?? {});

  return (
    <>
      <PageHeader title={t("نماذج المستندات")}>
        <button type="button" className="btn btn-primary" onClick={() => setEditor(EMPTY_EDITOR(docType))}>
          {t("+ نموذج جديد")}
        </button>
      </PageHeader>

      <div className="card card-pad" style={{ marginBottom: 14, display: "flex", gap: 8, flexWrap: "wrap" }}>
        {docTypes.map(([key, label]) => (
          <button
            key={key}
            type="button"
            className={`btn btn-sm${docType === key ? " btn-primary" : ""}`}
            onClick={() => setDocType(key)}
          >
            {t(label)}
          </button>
        ))}
      </div>

      <Alert>{templates.error || assignments.error || saveError || previewError}</Alert>
      {previewBusy && <Alert kind="info">{t("… جارٍ تجهيز المعاينة")}</Alert>}

      <div style={{ display: "grid", gap: 12 }}>
        {templates.loading && !templates.data ? (
          <Loading />
        ) : (templates.data ?? []).length === 0 ? (
          <div className="card">
            <Empty>{t("لا نماذج لهذا النوع بعد — أضف نموذجًا أو استخدم الشكل الكلاسيكي المدمج.")}</Empty>
          </div>
        ) : (
          (templates.data ?? []).map((tpl) => (
            <div key={tpl.id} className="card card-pad" style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
              <div style={{ flex: 1, minWidth: 220 }}>
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <strong>{tpl.name}</strong>
                  {tpl.is_default && <span className="badge badge-confirmed">{t("افتراضي الشركة")}</span>}
                  <span className="badge badge-confirmed">{t(LAYOUT_CARD[tpl.layout]?.title ?? tpl.layout)}</span>
                </div>
                <div className="muted" style={{ fontSize: 12.5, marginTop: 4 }}>
                  {dateTime(tpl.created_at)}
                  {tpl.config?.header_note ? ` · ${t("ترويسة")}: ${tpl.config.header_note}` : ""}
                  {tpl.config?.footer_note ? ` · ${t("تذييل")}: ${tpl.config.footer_note}` : ""}
                </div>
              </div>
              <button type="button" className="btn-view" disabled={previewBusy} onClick={() => openPreview(tpl.layout)}>
                {t("معاينة")}
              </button>
              {!tpl.is_default && (
                <button type="button" className="btn btn-sm" onClick={() => setDefault(tpl)}>
                  {t("اجعله الافتراضي")}
                </button>
              )}
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setEditor({
                  id: tpl.id, doc_type: tpl.doc_type, name: tpl.name, layout: tpl.layout,
                  header_note: tpl.config?.header_note ?? "", footer_note: tpl.config?.footer_note ?? "",
                  show_signature: !!tpl.config?.show_signature, accent: tpl.config?.accent ?? "#1f6feb",
                })}
              >
                {t("تعديل")}
              </button>
              <button type="button" className="btn btn-sm btn-delete" onClick={() => removeTemplate(tpl)}>
                {t("حذف")}
              </button>
            </div>
          ))
        )}
      </div>

      <div className="card card-pad" style={{ marginTop: 14, display: "flex", gap: 10, alignItems: "center" }}>
        <div style={{ flex: 1 }}>
          <strong>{t("الربط بالمستخدمين")}</strong>
          <div className="muted" style={{ fontSize: 12.5 }}>
            {t("كل مستخدم يطبع هذا النوع بنموذجه الخاص — ومن بلا ربط يطبع بافتراضي الشركة.")}
          </div>
        </div>
        <button type="button" className="btn btn-sm" onClick={() => { setAssignUserId(null); setAssignTemplate(""); setAssignOpen(true); }}>
          {t("إدارة الربط")}
        </button>
      </div>

      {/* ===== معاينة النموذج: صفحات تُرسم عبر pdf.js — تعمل حتى بلا عارض PDF مدمج ===== */}
      {previewUrl && (
        <Modal title={t("معاينة النموذج")} onClose={closePreview} fullscreen>
          {renderError && <Alert>{t("فشل رسم المعاينة")}: {renderError}</Alert>}
          <div ref={canvasHostRef} style={{ maxHeight: "68vh", overflow: "auto", background: "var(--card-2, #f6f7f9)", padding: 12, borderRadius: 8 }} />
          <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
            <button
              type="button"
              className="btn-print pill-lg"
              onClick={() => {
                const f = document.createElement("iframe");
                f.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;";
                f.src = previewUrl;
                document.body.appendChild(f);
                f.onload = () => {
                  try { f.contentWindow?.focus(); f.contentWindow?.print(); } catch { window.open(previewUrl, "_blank"); }
                  setTimeout(() => f.remove(), 60_000);
                };
              }}
            >
              {t("طباعة")}
            </button>
            <span style={{ flex: 1 }} />
            <button type="button" className="btn" onClick={closePreview}>{t("إغلاق")}</button>
          </div>
        </Modal>
      )}

      {/* ===== محرر النموذج ===== */}
      {editor && (
        <Modal title={editor.id ? t("تعديل النموذج") : t("نموذج جديد")} onClose={() => setEditor(null)}>
          <Field label={t("اسم النموذج")}>
            <input value={editor.name} onChange={(e) => setEditor({ ...editor, name: e.target.value })} placeholder={t("مثال: نموذج الورش")} />
          </Field>
          <div className="field-label" style={{ marginTop: 8 }}>{t("الشكل الجاهز")}</div>
          <div style={{ display: "grid", gap: 8 }}>
            {layouts.map(([key, label]) => (
              <label key={key} className="card card-pad" style={{ display: "flex", gap: 10, alignItems: "center", cursor: "pointer", padding: 10 }}>
                <input type="radio" name="layout" checked={editor.layout === key} onChange={() => setEditor({ ...editor, layout: key })} />
                <div>
                  <div style={{ fontWeight: 600 }}>{t(LAYOUT_CARD[key]?.title ?? label)}</div>
                  <div className="muted" style={{ fontSize: 12.5 }}>{t(LAYOUT_CARD[key]?.desc ?? label)}</div>
                </div>
              </label>
            ))}
          </div>
          <Field label={t("نص أعلى المستند (اختياري)")}>
            <input value={editor.header_note} onChange={(e) => setEditor({ ...editor, header_note: e.target.value })} placeholder={t("مثال: بسم الله — فاتورة ضريبية")} />
          </Field>
          <Field label={t("نص أسفل المستند (اختياري)")}>
            <input value={editor.footer_note} onChange={(e) => setEditor({ ...editor, footer_note: e.target.value })} placeholder={t("مثال: شكرًا لتعاملكم معنا")} />
          </Field>
          <Field label={t("لون الهوية")}>
            <input type="color" value={editor.accent} onChange={(e) => setEditor({ ...editor, accent: e.target.value })} />
          </Field>
          <label style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 6 }}>
            <input type="checkbox" checked={editor.show_signature} onChange={(e) => setEditor({ ...editor, show_signature: e.target.checked })} />
            <span>{t("إضافة خانات التوقيع (المستلم/المسلّم)")}</span>
          </label>
          <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
            <button type="button" className="btn" disabled={previewBusy} onClick={() => openPreview(editor.layout)}>
              {t("معاينة قبل الحفظ")}
            </button>
            <span style={{ flex: 1 }} />
            <button type="button" className="btn" onClick={() => setEditor(null)}>{t("إلغاء")}</button>
            <button type="button" className="btn btn-primary" disabled={saving || !editor.name.trim()} onClick={saveEditor}>
              {saving ? "…" : t("حفظ")}
            </button>
          </div>
        </Modal>
      )}

      {/* ===== الربط بالمستخدمين: اختيار الموظف من قائمة منسدلة ثم ربطه بالنموذج ===== */}
      {assignOpen && (
        <Modal title={t("الربط بالمستخدمين")} onClose={() => setAssignOpen(false)}>
          <p className="muted" style={{ fontSize: 13, marginTop: 0 }}>
            {t("اختر الموظف ثم النموذج — «افتراضي الشركة» يعني طباعة النموذج الافتراضي دون تفضيل خاص.")}
          </p>
          {(assignments.data ?? []).length === 0 ? (
            <Loading />
          ) : (
            <div style={{ display: "grid", gap: 10 }}>
              <Field label={t("الموظف")}>
                <select
                  value={assignUserId ?? ""}
                  onChange={(e) => {
                    const uid = Number(e.target.value) || null;
                    setAssignUserId(uid);
                    const row = (assignments.data ?? []).find((x) => x.user_id === uid);
                    setAssignTemplate(row?.template_id ? String(row.template_id) : "");
                  }}
                >
                  <option value="">{t("— اختر الموظف —")}</option>
                  {(assignments.data ?? []).map((r) => (
                    <option key={r.user_id} value={r.user_id}>
                      {r.full_name ? `${r.full_name} (${r.username})` : r.username}
                    </option>
                  ))}
                </select>
              </Field>
              {assignUserId != null && (
                <Field label={t("النموذج المرتبط")}>
                  <select value={assignTemplate} onChange={(e) => setAssignTemplate(e.target.value)}>
                    <option value="">{t("افتراضي الشركة")}</option>
                    {(templates.data ?? []).map((tpl) => (
                      <option key={tpl.id} value={tpl.id}>{tpl.name}</option>
                    ))}
                  </select>
                </Field>
              )}
              {assignUserId != null && (
                <p className="muted" style={{ fontSize: 12.5, margin: 0 }}>
                  {t("الربط الحالي")}: {(assignments.data ?? []).find((x) => x.user_id === assignUserId)?.template_id
                    ? (templates.data ?? []).find((tpl) => tpl.id === (assignments.data ?? []).find((x) => x.user_id === assignUserId)?.template_id)?.name
                    : t("افتراضي الشركة")}
                </p>
              )}
            </div>
          )}
          <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
            <span style={{ flex: 1 }} />
            <button type="button" className="btn" onClick={() => setAssignOpen(false)}>{t("إلغاء")}</button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={saving || assignUserId == null}
              onClick={() => {
                if (assignUserId == null) return;
                runSave(async () => {
                  await api.put("/doc-templates/assignments", {
                    user_id: assignUserId,
                    doc_type: docType,
                    template_id: assignTemplate === "" ? null : Number(assignTemplate),
                  });
                  setAssignOpen(false);
                  setAssignUserId(null);
                  setAssignTemplate("");
                  afterSave();
                });
              }}
            >
              {saving ? "…" : t("حفظ الربط")}
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
