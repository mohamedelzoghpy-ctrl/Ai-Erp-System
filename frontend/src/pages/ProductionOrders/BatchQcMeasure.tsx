/** نافذة قياسات الجودة للدفعة — إدخال القراءات وحساب المطابقة وإعادة الفحص (مقسّم من ProductionOrders.tsx). */
import { useState } from "react";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { useAction, useFetch } from "../../hooks";
import type { QcMeasurementsOut, QcTemplate } from "../../types";
import { Alert, Empty, Loading, Modal } from "../../ui";

/** نافذة قياسات الجودة للدفعة — تجمع معايير النماذج المطلوبة لمنتج الأمر وتحسب المطابقة. */
export function BatchQcMeasure({ productId, batchId, batchNo, onClose }: { productId: number; batchId: number; batchNo: string; onClose: () => void }) {
  const { t } = useI18n();
  const req = useFetch(() => api.get<{ template_ids: number[] }>(`/qc/products/${productId}`), `qc-req-${productId}`);
  const templates = useFetch(() => api.get<QcTemplate[]>("/qc/templates"), "qc-templates");
  const saved = useFetch(() => api.get<QcMeasurementsOut>(`/qc/batches/${batchId}/results`), `qc-res-${batchId}`);
  const history = useFetch(() => api.get<QcMeasurementsOut>(`/qc/batches/${batchId}/results?all_attempts=true`), `qc-hist-${batchId}`);
  const { busy, error, run } = useAction();
  const [values, setValues] = useState<Record<number, { value_num: string; value_text: string }>>({});
  const [savedVerdict, setSavedVerdict] = useState<QcMeasurementsOut | null>(null);

  const startRetest = () => {
    void run(async () => {
      await api.post(`/qc/batches/${batchId}/retest`);
      setValues({});
      setSavedVerdict(null);
      saved.reload();
      history.reload();
    });
  };

  const requiredIds = req.data?.template_ids ?? [];
  const params = (templates.data ?? [])
    .filter((tp) => requiredIds.includes(tp.id) && tp.is_active)
    .flatMap((tp) => tp.parameters);

  const save = () => {
    const results = params
      .filter((p) => {
        const v = values[p.id];
        return v && (v.value_num !== "" || v.value_text.trim() !== "");
      })
      .map((p) => {
        const v = values[p.id];
        return { parameter_id: p.id, value_num: p.param_type === "number" && v.value_num !== "" ? Number(v.value_num) : null, value_text: p.param_type === "bool" ? v.value_text : v.value_text || null };
      });
    if (results.length === 0) return;
    void run(async () => {
      const out = await api.post<QcMeasurementsOut>(`/qc/batches/${batchId}/results`, { results });
      setSavedVerdict(out);
    });
  };

  return (
    <Modal title={`🧪 ${t("قياسات الجودة")} ${batchNo}`} onClose={onClose} wide>
      <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 8, flexWrap: "wrap" }}>
        <span className="badge" style={{ background: "#e3f2fd", color: "#0d47a1", borderRadius: 999, padding: "2px 10px", fontSize: 12 }}>
          {t("المحاولة")} {saved.data?.attempt ?? 1}{(saved.data?.attempts_count ?? 1) > 1 ? ` / ${saved.data?.attempts_count}` : ""}
        </span>
        {(saved.data?.attempts_count ?? 1) > 1 && <small className="muted">{t("القياسات السابقة محفوظة — استعرضها بالسجل أدناه")}</small>}
        <button className="btn btn-sm" style={{ marginLeft: "auto" }} disabled={busy} onClick={startRetest}>
          {busy ? t("…") : t("🔄 إعادة فحص — محاولة جديدة")}
        </button>
      </div>
      {error && <Alert kind="error">{error}</Alert>}
      {savedVerdict && (
        <Alert kind={savedVerdict.overall_pass === false ? "error" : "info"}>
          {savedVerdict.overall_pass === true ? "✅ " + t("جميع المعايير مطابقة") : savedVerdict.overall_pass === false ? "⛔ " + t("توجد معايير غير مطابقة — لا تعتمد الدفعة") : t("قياسات جزئية")}
        </Alert>
      )}
      {req.loading || templates.loading ? <Loading /> : params.length === 0 ? (
        <Empty>{t("لا نماذج فحص مطلوبة لهذا المنتج — اربط نموذجًا من صفحة الجودة")}</Empty>
      ) : (
        <>
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>{t("المعيار")}</th><th>{t("النطاق المطلوب")}</th><th>{t("القراءة")}</th><th>{t("الحكم")}</th></tr>
              </thead>
              <tbody>
                {params.map((p) => {
                  const existing = (saved.data?.results ?? []).find((r) => r.parameter_id === p.id);
                  const v = values[p.id] ?? { value_num: existing?.value_num != null ? String(existing.value_num) : "", value_text: existing?.value_text ?? "" };
                  const pass = savedVerdict?.results.find((r) => r.parameter_id === p.id)?.pass_fail ?? existing?.pass_fail ?? null;
                  return (
                    <tr key={p.id}>
                      <td>{p.name}{p.unit ? <small className="muted"> ({p.unit})</small> : null}</td>
                      <td>{p.param_type === "number" ? <small className="muted" dir="ltr">{p.min_value ?? "—"} : {p.max_value ?? "—"}</small> : <small className="muted">{t("مطابق/غير مطابق")}</small>}</td>
                      <td>
                        {p.param_type === "number" ? (
                          <input type="number" step="0.001" dir="ltr" style={{ width: 110 }} value={v.value_num} onChange={(e) => setValues((s) => ({ ...s, [p.id]: { ...v, value_num: e.target.value } }))} />
                        ) : (
                          <select value={v.value_text} onChange={(e) => setValues((s) => ({ ...s, [p.id]: { ...v, value_text: e.target.value } }))}>
                            <option value="">—</option>
                            <option value="مطابق">{t("مطابق")}</option>
                            <option value="غير مطابق">{t("غير مطابق")}</option>
                          </select>
                        )}
                      </td>
                      <td>
                        {pass == null ? <span className="badge badge-muted">—</span> : pass ? <span className="badge badge-confirmed">{t("مطابق")}</span> : <span className="badge badge-cancelled">{t("غير مطابق")}</span>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="form-actions">
            <button type="button" className="btn btn-primary" disabled={busy} onClick={save}>{t("حفظ القياسات")}</button>
            <button type="button" className="btn" onClick={onClose}>{t("إغلاق")}</button>
          </div>
        </>
      )}
    </Modal>
  );
}
