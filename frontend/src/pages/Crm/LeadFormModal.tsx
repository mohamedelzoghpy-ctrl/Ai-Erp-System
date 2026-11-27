/** نافذة إضافة/تعديل عميل محتمل — بيانات القائد والمصدر والمرحلة والمتابعة (مقسّم من Crm.tsx). */
import type { Dispatch, FormEvent, SetStateAction } from "react";
import { useI18n } from "../../i18n";
import { Alert, Field, Modal } from "../../ui";
import type { Fetched } from "../../hooks";
import { SOURCES, SOURCE_LABELS, STAGES, STAGE_LABELS, type Lead, type LeadForm } from "./shared";

/** نموذج إضافة/تعديل عميل محتمل: يعمل للإنشاء والتعديل حسب قيمة editing. */
export function LeadFormModal({ editing, f, setF, busy, error, reps, onSubmit, onClose }: {
  editing: Lead | null;
  f: LeadForm;
  setF: Dispatch<SetStateAction<LeadForm>>;
  busy: boolean;
  error: string | null;
  reps: Fetched<{ id: number; name: string; code: string }[]>;
  onSubmit: (e: FormEvent) => void;
  onClose: () => void;
}) {
  const { t } = useI18n();
  return (
    <Modal title={editing ? `${t("تعديل — ")}${editing.name}` : t("إضافة عميل محتمل")} onClose={onClose} wide>
      <form onSubmit={onSubmit}>
        <Alert>{error}</Alert>
        <div className="form-grid">
          <Field label={t("اسم الشخص المسؤول")}>
            <input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required maxLength={150} />
          </Field>
          <Field label={t("اسم الشركة / النشاط")}>
            <input value={f.company_name} onChange={(e) => setF({ ...f, company_name: e.target.value })} maxLength={150} placeholder={t("اختياري")} />
          </Field>
          <Field label={t("الهاتف")}>
            <input dir="ltr" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} maxLength={50} placeholder={t("اختياري")} />
          </Field>
          <Field label={t("البريد الإلكتروني")}>
            <input dir="ltr" type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} maxLength={150} placeholder={t("اختياري")} />
          </Field>
          <Field label={t("المصدر")}>
            <select value={f.source} onChange={(e) => setF({ ...f, source: e.target.value })}>
              {SOURCES.map((s) => (
                <option key={s} value={s}>{t(SOURCE_LABELS[s] ?? s)}</option>
              ))}
            </select>
          </Field>
          {editing ? (
            <>
              <Field label={t("المرحلة")}>
                <select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}>
                  {STAGES.map((s) => (
                    <option key={s.key} value={s.key}>{(STAGE_LABELS as any)[s.key]}</option>
                  ))}
                </select>
              </Field>
              {f.status === "lost" && (
                <Field label={t("سبب الفقد")} hint={t("مطلوب عند النقل إلى مفقود")}>
                  <input value={f.lost_reason} onChange={(e) => setF({ ...f, lost_reason: e.target.value })} maxLength={200} placeholder={t("سعر منافس / بلا استجابة…")} />
                </Field>
              )}
            </>
          ) : null}
          <Field label={t("القيمة المتوقعة")}>
            <input dir="ltr" inputMode="decimal" value={f.expected_value} onChange={(e) => setF({ ...f, expected_value: e.target.value.replace(/[^0-9.]/g, "") })} placeholder="0" />
          </Field>
          <Field label={t("موعد المتابعة القادم")} hint={t("يقود تنبيهات «متابعات اليوم» وإشعارات المندوب")}>
            <input type="datetime-local" dir="ltr" value={f.next_follow_up_at} onChange={(e) => setF({ ...f, next_follow_up_at: e.target.value })} />
          </Field>
          <Field label={t("المندوب المسؤول")}>
            <select value={f.assigned_rep_id} onChange={(e) => setF({ ...f, assigned_rep_id: e.target.value })}>
              <option value="">{t("بلا تعيين")}</option>
              {(reps.data ?? []).map((r) => (
                <option key={r.id} value={r.id}>{r.name}</option>
              ))}
            </select>
          </Field>
        </div>
        <Field label={t("العنوان")}>
          <input value={f.address} onChange={(e) => setF({ ...f, address: e.target.value })} placeholder={t("اختياري")} />
        </Field>
        <Field label={t("ملاحظات")}>
          <textarea rows={2} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} placeholder={t("اختياري")} />
        </Field>
        <div className="form-actions" style={{ marginTop: 14 }}>
          <button type="submit" className="btn btn-primary" disabled={busy || !f.name.trim()}>
            {busy ? t("جارٍ الحفظ…") : editing ? t("حفظ التعديلات") : t("إنشاء")}
          </button>
          <button type="button" className="btn" onClick={onClose}>
            {t("إلغاء")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
