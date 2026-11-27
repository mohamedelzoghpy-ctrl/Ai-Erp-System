/** خط البيع المرئي (كانبان) — أعمدة المراحل بسحب وإفلات البطاقات (مقسّم من Crm.tsx). */
import { useState } from "react";
import { useI18n } from "../../i18n";
import { money } from "../../format";
import { Loading } from "../../ui";
import { useNow } from "../../hooks";
import { STAGES, STAGE_LABELS, dtLocal, type Lead } from "./shared";

/** خط البيع المرئي: أعمدة المراحل بسحب وإفلات البطاقات (نمط ScheduleBoard). */
export function LeadKanban({ leads, loading, canUpdate, onMove, onOpenActs, onEdit, onQuote }: {
  leads: Lead[];
  loading: boolean;
  canUpdate: boolean;
  onMove: (leadId: number, newStatus: string) => void;
  onOpenActs: (l: Lead) => void;
  onEdit: (l: Lead) => void;
  onQuote: (l: Lead) => void;
}) {
  const { t } = useI18n();
  const now = useNow();
  const [dragId, setDragId] = useState<number | null>(null);
  const [dragOver, setDragOver] = useState<string | null>(null);
  if (loading) return <div className="card"><Loading /></div>;
  const isOverdue = (l: Lead) => l.next_follow_up_at && new Date(l.next_follow_up_at).getTime() < now && !["won", "lost"].includes(l.status);
  const isToday = (l: Lead) => l.next_follow_up_at && !isOverdue(l) && new Date(l.next_follow_up_at).toDateString() === new Date(now).toDateString();
  return (
    <div className="crm-kanban">
      {STAGES.map((s) => {
        const col = leads.filter((l) => l.status === s.key);
        const total = col.reduce((sum, l) => sum + Number(l.expected_value || 0), 0);
        return (
          <div
            key={s.key}
            className={`crm-col${dragOver === s.key ? " drag-over" : ""}`}
            onDragOver={(e) => { if (canUpdate) { e.preventDefault(); setDragOver(s.key); } }}
            onDragLeave={() => setDragOver((cur) => (cur === s.key ? null : cur))}
            onDrop={(e) => { e.preventDefault(); setDragOver(null); const id = dragId; setDragId(null); if (id != null) onMove(id, s.key); }}
          >
            <div className="crm-col-head" style={{ background: s.bg, color: s.color }}>
              <b>{t((STAGE_LABELS as any)[s.key])}</b>
              <span>{col.length} · {money(total)}</span>
            </div>
            <div className="crm-col-body">
              {col.length === 0 ? <div className="muted" style={{ fontSize: 12, textAlign: "center", padding: 10 }}>—</div> : col.map((l) => (
                <div
                  key={l.id}
                  className={`crm-card${dragId === l.id ? " dragging" : ""}${isOverdue(l) ? " crm-overdue" : ""}`}
                  draggable={canUpdate && l.status !== "won"}
                  onDragStart={() => setDragId(l.id)}
                  onDragEnd={() => { setDragId(null); setDragOver(null); }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
                    <b>{l.name}</b>
                    <small className="muted" dir="ltr">{l.code}</small>
                  </div>
                  {l.company_name && <div style={{ fontSize: 12 }} className="muted">{l.company_name}</div>}
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, marginTop: 4 }}>
                    <span>{money(l.expected_value)}</span>
                    {l.phone && (
                      <span dir="ltr">
                        <a href={`tel:${l.phone}`}>{l.phone}</a>
                        {l.phone.replace(/[^0-9]/g, "").length >= 8 && (
                          <>
                            {" "}
                            <a href={`https://wa.me/${(l.phone.startsWith("0") ? "2" : "") + l.phone.replace(/[^0-9]/g, "")}`} target="_blank" rel="noreferrer" title="WhatsApp">💬</a>
                          </>
                        )}
                      </span>
                    )}
                  </div>
                  {l.next_follow_up_at && (
                    <div style={{ fontSize: 11.5, marginTop: 4, color: isOverdue(l) ? "#b42318" : isToday(l) ? "#9a6700" : "#57606a" }}>
                      ⏰ {isOverdue(l) ? t("متأخرة: ") : ""}{dtLocal(l.next_follow_up_at)}
                    </div>
                  )}
                  <div className="crm-card-actions" style={{ display: "flex", gap: 4, marginTop: 6 }}>
                    <button className="crm-card-action crm-card-follow" title={t("متابعة")} onClick={() => onOpenActs(l)}>📞 {t("متابعة")}</button>
                    <button className="crm-card-action" title={t("تعديل")} onClick={() => onEdit(l)}>{t("تعديل")}</button>
                    {l.status !== "won" && l.status !== "lost" && (
                      <button className="crm-card-action crm-card-quote" title={t("عرض سعر")} onClick={() => onQuote(l)}>🧾 {t("عرض")}</button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}
