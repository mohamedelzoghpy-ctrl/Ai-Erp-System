/** نافذة أنشطة المتابعة — قائمة الأنشطة وإضافة مكالمة/اجتماع/ملاحظة (مقسّم من Crm.tsx). */
import { useState, type FormEvent } from "react";
import { api } from "../../api";
import { usePagedList } from "../../hooks";
import { useI18n } from "../../i18n";
import { dateTime } from "../../format";
import { Alert, Empty, Field, Loading, Modal, Pager } from "../../ui";
import type { Lead } from "./shared";

type Activity = { id: number; kind: string; body: string; created_at: string };

/** أنشطة المتابعة: قائمة + إضافة مكالمة/اجتماع/ملاحظة. */
export function ActivitiesModal({ lead, onClose }: { lead: Lead; onClose: () => void }) {
  const { t } = useI18n();
  const list = usePagedList<Activity>(`/crm/leads/${lead.id}/activities`, {});
  const [kind, setKind] = useState("note");
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const KIND_LABELS: Record<string, string> = { note: "📝 ملاحظة", call: "📞 مكالمة", meeting: "🤝 اجتماع" };
  const KIND_COLORS: Record<string, string> = { note: "#57606a", call: "#0d47a1", meeting: "#6b21a8" };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await api.post(`/crm/leads/${lead.id}/activities`, { kind, body: body.trim() });
      setBody("");
      list.reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title={`📞 ${t("متابعة — ")}${lead.name}`} onClose={onClose} wide>
      <form onSubmit={submit} style={{ marginBottom: 14 }}>
        <Alert>{error}</Alert>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end" }}>
          <Field label={t("نوع النشاط")}>
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              {Object.keys(KIND_LABELS).map((k) => (
                <option key={k} value={k}>{t(KIND_LABELS[k])}</option>
              ))}
            </select>
          </Field>
          <div style={{ flex: 1, minWidth: 220 }}>
            <Field label={t("التفاصيل")}>
              <input value={body} onChange={(e) => setBody(e.target.value)} required placeholder={t("ما الذي حدث في هذه المتابعة؟")} />
            </Field>
          </div>
          <button type="submit" className="btn btn-primary" disabled={busy || !body.trim()}>{busy ? t("…") : t("تسجيل")}</button>
        </div>
      </form>
      <div className="table-wrap">
        {list.loading && !list.data ? (
          <Loading />
        ) : list.data && list.data.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>{t("النوع")}</th>
                <th>{t("التفاصيل")}</th>
                <th>{t("التاريخ")}</th>
              </tr>
            </thead>
            <tbody>
              {list.data.map((a) => (
                <tr key={a.id}>
                  <td>
                    <span className="badge" style={{ background: "#f6f8fa", color: KIND_COLORS[a.kind] ?? "#57606a", borderRadius: 999, padding: "2px 10px", fontSize: 12, fontWeight: 700 }}>
                      {t(KIND_LABELS[a.kind] ?? a.kind)}
                    </span>
                  </td>
                  <td>{a.body}</td>
                  <td>{dateTime(a.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{t("لا أنشطة متابعة بعد — سجل أول مكالمة أو اجتماع.")}</Empty>
        )}
      </div>
      <Pager list={list} />
    </Modal>
  );
}
