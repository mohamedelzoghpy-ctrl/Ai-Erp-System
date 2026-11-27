/** إدارة خطوط الإنتاج — إضافة وتعديل وحذف الخطوط مع السعة وتكلفة الساعة (مقسّم من ProductionOrders.tsx). */
import { useState } from "react";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { useAction, useFetch } from "../../hooks";
import { money } from "../../format";
import type { ProductionLine } from "../../types";
import { ActiveBadge, Alert, Empty, Loading, Modal } from "../../ui";
import type { FormEvent } from "react";

export function ProductionLinesModal({ onClose, onChanged }: { onClose: () => void; onChanged: () => void }) {
  const { t } = useI18n();
  const lines = useFetch(() => api.get<ProductionLine[]>("/production-lines"), "lines-manage");
  const act = useAction();
  const [deletingLine, setDeletingLine] = useState<ProductionLine | null>(null);
  const [name, setName] = useState("");
  const [capacity, setCapacity] = useState("");
  const [hourly, setHourly] = useState("");
  const [editing, setEditing] = useState<ProductionLine | null>(null);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void act.run(async () => {
      const body = {
        name: name.trim(),
        capacity_per_hour: capacity === "" ? null : Number(capacity),
        hourly_cost: hourly === "" ? null : hourly,
      };
      if (editing) await api.patch(`/production-lines/${editing.id}`, body);
      else await api.post("/production-lines", body);
      setName(""); setCapacity(""); setHourly(""); setEditing(null);
      lines.reload();
      onChanged();
    });
  };

  return (
    <Modal title={t("⚙️ خطوط الإنتاج")} onClose={onClose} wide>
      <form onSubmit={submit} style={{ display: "flex", gap: 8, alignItems: "flex-end", flexWrap: "wrap", marginBottom: 10 }}>
        <label className="range-field">
          <span className="field-label">{t("اسم الخط")}</span>
          <input value={name} onChange={(e) => setName(e.target.value)} required maxLength={150} style={{ width: 180 }} />
        </label>
        <label className="range-field">
          <span className="field-label">{t("السعة/ساعة")}</span>
          <input type="number" min="1" step="1" value={capacity} onChange={(e) => setCapacity(e.target.value)} style={{ width: 110 }} placeholder={t("اختياري")} />
        </label>
        <label className="range-field">
          <span className="field-label">{t("تكلفة الساعة")}</span>
          <input type="number" min="0" step="0.01" value={hourly} onChange={(e) => setHourly(e.target.value)} style={{ width: 110 }} placeholder={t("اختياري")} />
        </label>
        <button type="submit" className="btn btn-primary" disabled={act.busy || !name.trim()} style={{ marginBottom: 2 }}>
          {editing ? t("حفظ التعديل") : t("+ إضافة خط")}
        </button>
        {editing && <button type="button" className="btn" onClick={() => { setEditing(null); setName(""); setCapacity(""); setHourly(""); }}>{t("إلغاء التعديل")}</button>}
      </form>
      <Alert>{act.error || lines.error}</Alert>
      <div className="table-wrap">
        {lines.loading && !lines.data ? (
          <Loading />
        ) : lines.data && lines.data.length > 0 ? (
          <table>
            <thead>
              <tr><th>{t("اسم الخط")}</th><th className="num">{t("السعة/ساعة")}</th><th className="num">{t("تكلفة الساعة")}</th><th>{t("الحالة")}</th><th>{t("إجراءات")}</th></tr>
            </thead>
            <tbody>
              {lines.data.map((l) => (
                <tr key={l.id}>
                  <td>{l.name}</td>
                  <td className="num">{l.capacity_per_hour ?? "—"}</td>
                  <td className="num">{l.hourly_cost ? money(l.hourly_cost) : "—"}</td>
                  <td><ActiveBadge active={l.is_active} /></td>
                  <td className="actions">
                    <button className="btn-edit" onClick={() => { setEditing(l); setName(l.name); setCapacity(l.capacity_per_hour ? String(l.capacity_per_hour) : ""); setHourly(l.hourly_cost ?? ""); }}>{t("تعديل")}</button>{" "}
                    <button className="btn-delete" onClick={() => setDeletingLine(l)}>
                      {t("حذف")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{t("لا توجد خطوط إنتاج — أضف أول خط.")}</Empty>
        )}
      </div>

      {deletingLine && (
        <Modal title={`${t("حذف خط الإنتاج — ")}${deletingLine.name}`} onClose={() => setDeletingLine(null)}>
          <p style={{ margin: "0 0 6px" }}>
            {t("هل أنت متأكد من حذف خط الإنتاج ")}<strong>{deletingLine.name}</strong>{t("؟ لا يمكن الرجوع بعد الحذف.")}
          </p>
          <div className="form-actions" style={{ marginTop: 14 }}>
            <button
              className="btn-delete"
              disabled={act.busy}
              onClick={() => void act.run(async () => {
                await api.del(`/production-lines/${deletingLine.id}`);
                setDeletingLine(null);
                lines.reload();
              })}
            >
              {act.busy ? t("جارٍ الحذف…") : t("نعم، حذف")}
            </button>
            <button type="button" className="btn" onClick={() => setDeletingLine(null)}>
              {t("إلغاء")}
            </button>
          </div>
        </Modal>
      )}
    </Modal>
  );
}
