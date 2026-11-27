/** تفاصيل أمر التصنيع — الاستهلاك والمراحل والتكاليف والدفعات وإرجاع المواد والتفكيك (مقسّم من ProductionOrders.tsx). */
import { useState } from "react";
import { api } from "../../api";
import { useAuth } from "../../auth";
import { useI18n } from "../../i18n";
import { money, num } from "../../format";
import { useAction, useFetch } from "../../hooks";
import { PRODUCTION_STATUS_LABEL } from "../../types";
import type { ProductionOrder } from "../../types";
import { Alert, Empty, Field, Loading, Modal } from "../../ui";
import type { FormEvent } from "react";
import { BatchQcMeasure } from "./BatchQcMeasure";
import { LotTrace } from "./LotTrace";
import { SubcontractPanel } from "./SubcontractPanel";
import { VariancesPanel } from "./VariancesPanel";

export function ProductionDetailsModal({ orderId, onClose, onChanged }: { orderId: number; onClose: () => void; onChanged: () => void }) {
  const { t } = useI18n();
  const { can } = useAuth(); // بوابة الصلاحيات داخل التفاصيل (تدقيق 2026-11-19)
  const order = useFetch(() => api.get<ProductionOrder>(`/production-orders/${orderId}`), `po-details-${orderId}`);
  const [qcMeasure, setQcMeasure] = useState<{ batchId: number; batchNo: string } | null>(null);
  const children = useFetch(() => api.get<ProductionOrder[]>(`/production-orders/${orderId}/children`), `po-children-${orderId}`);
  const o = order.data;
  const act = useAction();
  const [costType, setCostType] = useState<"labor" | "overhead" | "subcontract">("labor");
  const [costAmount, setCostAmount] = useState("");
  const [costDesc, setCostDesc] = useState("");
  const [rejectingBatch, setRejectingBatch] = useState<{ id: number; batch_no: string } | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [deletingCost, setDeletingCost] = useState<{ id: number; label: string } | null>(null);
  // إرجاع مواد جزئي: مكوّن مصروف + كمية ≤ المُستهلك — Dr مخزون/Cr WIP بتكلفة الاستهلاك الأصلية
  const [retComp, setRetComp] = useState<number | "">("");
  const [retQty, setRetQty] = useState("");
  const [retReason, setRetReason] = useState("");
  // مرتجع تامة الصنع + تفكيك الانحرافات (للأوامر المكتملة)
  const [fgRetQty, setFgRetQty] = useState("");
  const [fgRetBatch, setFgRetBatch] = useState("");
  const [fgRetReason, setFgRetReason] = useState("");
  const [showVariances, setShowVariances] = useState(false);
  // تقدم مرحلة: مكتمل + هالك (يحمّل أجور مركز التشغيل آليًا عند الارتباط)
  const [progOp, setProgOp] = useState<{ seq: number; name: string } | null>(null);
  const [progDone, setProgDone] = useState("");
  const [progScrap, setProgScrap] = useState("");
  const COST_TYPE_LABEL: Record<string, string> = { labor: t("أجور تشغيل"), overhead: t("أعباء غير مباشرة"), subcontract: t("تكلفة تصنيع خارجي") };

  const doFgReturn = (e: FormEvent) => {
    e.preventDefault();
    if (!o || !fgRetQty) return;
    void act.run(async () => {
      await api.post(`/production-orders/${o.id}/fg-return`, {
        qty: Number(fgRetQty),
        batch_no: fgRetBatch.trim() || null,
        reason: fgRetReason.trim() || null,
      });
      setFgRetQty("");
      setFgRetBatch("");
      setFgRetReason("");
      order.reload();
      onChanged();
    });
  };

  const doOperationProgress = (e: FormEvent) => {
    e.preventDefault();
    if (!o || !progOp) return;
    void act.run(async () => {
      await api.post(`/production-orders/${o.id}/operations/${progOp.seq}/progress`, {
        qty_done: Number(progDone) || 0,
        qty_scrapped: Number(progScrap) || 0,
      });
      setProgOp(null);
      setProgDone("");
      setProgScrap("");
      order.reload();
      onChanged();
    });
  };

  const doMaterialReturn = (e: FormEvent) => {
    e.preventDefault();
    if (!o || retComp === "" || !retQty) return;
    void act.run(async () => {
      await api.post(`/production-orders/${o.id}/material-return`, {
        component_id: Number(retComp),
        qty: Number(retQty),
        reason: retReason.trim() || null,
      });
      setRetComp("");
      setRetQty("");
      setRetReason("");
      order.reload();
      onChanged();
    });
  };

  const doReject = () => {
    if (!o || !rejectingBatch) return;
    void act.run(async () => {
      await api.post(`/production-orders/${o.id}/batches/${rejectingBatch.id}/qc`, {
        result: "rejected",
        notes: rejectReason.trim() || null,
      });
      setRejectingBatch(null);
      setRejectReason("");
      order.reload();
      onChanged();
    });
  };

  const doDeleteCost = () => {
    if (!o || !deletingCost) return;
    void act.run(async () => {
      await api.del(`/production-orders/${o.id}/costs/${deletingCost.id}`);
      setDeletingCost(null);
      order.reload();
      onChanged();
    });
  };

  const materialsTotal = (o?.consumptions ?? []).reduce((s, c) => s + Number(c.qty) * Number(c.unit_cost), 0);
  const costsTotal = Number(o?.costs_total ?? 0);
  const totalCost = materialsTotal + costsTotal;
  const editable = o ? o.status === "draft" || o.status === "in_progress" : false;
  const canCosts = editable && can("manufacturing.order.costs");
  const canQc = editable && can("manufacturing.order.qc");

  const addCost = (e: FormEvent) => {
    e.preventDefault();
    if (!o) return;
    void act.run(async () => {
      await api.post(`/production-orders/${o.id}/costs`, {
        cost_type: costType,
        amount: costAmount,
        description: costDesc.trim() || null,
      });
      setCostAmount("");
      setCostDesc("");
      order.reload();
      onChanged();
    });
  };

  return (
    <Modal title={`${t("تفاصيل أمر التصنيع ")}${o?.code ?? ""}`} onClose={onClose} wide>
      {order.loading && !o ? (
        <Loading />
      ) : o ? (
        <>
          <p className="muted" style={{ marginTop: 0, fontSize: 13 }}>
            {t("المنتج: ")}<b>{o.product_name}</b>{t(" · المخطط: ")}<b>{num(o.qty_planned)}</b>{t(" · المنتج: ")}<b>{num(o.qty_produced)}</b>{t(" · الحالة: ")}<b>{PRODUCTION_STATUS_LABEL[o.status]}</b>
          </p>
          {o && o.subcontractor_id && (
            <SubcontractPanel orderId={orderId} onChanged={() => { order.reload(); onChanged(); }} />
          )}
          <h4 style={{ margin: "12px 0 6px" }}>📦 {t("اللوطات المستهلكة (التتبع العكسي)")}</h4>
          <LotTrace orderId={orderId} />
          <h4 style={{ margin: "12px 0 6px" }}>{t("الخامات المصروفة")}</h4>
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>{t("المكوّن")}</th><th>{t("الوحدة")}</th><th className="num">{t("الكمية")}</th><th className="num">{t("تكلفة الوحدة")}</th><th className="num">{t("الإجمالي")}</th></tr>
              </thead>
              <tbody>
                {o.consumptions.length > 0 ? o.consumptions.map((c) => (
                  <tr key={c.component_id}>
                    <td>{c.component_name ?? `#${c.component_id}`}</td>
                    <td>{c.component_unit ?? "—"}</td>
                    <td className="num">{num(c.qty)}</td>
                    <td className="num">{money(c.unit_cost)}</td>
                    <td className="num">{money(Number(c.qty) * Number(c.unit_cost))}</td>
                  </tr>
                )) : (
                  <tr><td colSpan={5}><Empty>{t("لم يتم صرف خامات بعد — ابدأ التشغيل أولًا.")}</Empty></td></tr>
                )}
              </tbody>
            </table>
          </div>

          {o.status === "in_progress" && o.consumptions.length > 0 && can("manufacturing.order.issue") && (
            <form onSubmit={doMaterialReturn} style={{ display: "flex", gap: 8, alignItems: "flex-end", flexWrap: "wrap", marginTop: 8 }}>
              <label className="range-field">
                <span className="field-label">{t("إرجاع خامة")}</span>
                <select value={String(retComp)} onChange={(e) => setRetComp(e.target.value === "" ? "" : Number(e.target.value))} style={{ minWidth: 180 }}>
                  <option value="">— اختر المكوّن —</option>
                  {o.consumptions.map((c) => (
                    <option key={c.component_id} value={c.component_id}>{c.component_name ?? `#${c.component_id}`}</option>
                  ))}
                </select>
              </label>
              <label className="range-field">
                <span className="field-label">{t("الكمية")}</span>
                <input type="number" min="1" step="0.001" value={retQty} onChange={(e) => setRetQty(e.target.value)} style={{ width: 110 }} />
              </label>
              <label className="range-field">
                <span className="field-label">{t("السبب")}</span>
                <input value={retReason} onChange={(e) => setRetReason(e.target.value)} maxLength={200} placeholder={t("اختياري")} style={{ width: 160 }} />
              </label>
              <button type="submit" className="btn btn-sm" disabled={act.busy || retComp === "" || !retQty} style={{ marginBottom: 2 }}>
                {act.busy ? t("…") : t("↩ إرجاع للمخزن")}
              </button>
              <small className="muted" style={{ fontSize: 11.5 }}>
                {t("يُرجع بتكلفة الاستهلاك الأصلية (Dr مخزون / Cr WIP) ويعيد اللوطات المرتبطة.")}
              </small>
            </form>
          )}

          {(o.operations?.length ?? 0) > 0 && (
            <>
              <h4 style={{ margin: "14px 0 6px" }}>{t("مسار التشغيل (المراحل)")}</h4>
              <div className="table-wrap">
                <table style={{ fontSize: 12.5 }}>
                  <thead>
                    <tr>
                      <th className="num">#</th>
                      <th>{t("المرحلة")}</th>
                      <th>{t("مركز التشغيل")}</th>
                      <th className="num">{t("دقائق/وحدة")}</th>
                      <th className="num">{t("المنفَّذ")}</th>
                      <th className="num">{t("الهالك")}</th>
                      <th>{t("الخامات")}</th>
                      <th>{t("الحالة")}</th>
                      <th>{t("إجراءات")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {o.operations!.map((op) => (
                      <tr key={op.id}>
                        <td className="num">{op.seq}</td>
                        <td>{op.name}</td>
                        <td>{op.work_center_name ?? "—"}</td>
                        <td className="num">{num(op.run_minutes_per_unit)}</td>
                        <td className="num">{num(op.qty_done)}</td>
                        <td className="num">{op.qty_scrapped ? num(op.qty_scrapped) : "—"}</td>
                        <td>{op.issued ? <span className="badge badge-confirmed">{t("مصروف")}</span> : <span className="badge badge-draft">{t("بانتظار الصرف")}</span>}</td>
                        <td>{op.status === "done" ? t("مكتملة") : op.status === "in_progress" ? t("جارية") : t("معلّقة")}</td>
                        <td className="actions">
                          {o.status === "in_progress" && !op.issued && can("manufacturing.order.operations_issue") && (
                            <button className="btn btn-sm" disabled={act.busy} title={t("صرف خامات هذه المرحلة من مخزن الخامات")}
                              onClick={() => void act.run(async () => {
                                await api.post(`/production-orders/${o.id}/operations/${op.seq}/issue`);
                                order.reload();
                                onChanged();
                              })}>
                              {t("صرف المرحلة")}
                            </button>
                          )}{" "}
                          {o.status === "in_progress" && op.status !== "done" && can("manufacturing.order.operations_progress") && (
                            <button className="btn btn-sm" onClick={() => { setProgOp({ seq: op.seq, name: op.name }); setProgDone(""); setProgScrap(""); }}>
                              {t("تقدم")}
                            </button>
                          )}
                          {op.status === "done" && <span className="muted">—</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}

          <h4 style={{ margin: "14px 0 6px" }}>{t("الأجور والأعباء غير المباشرة")}</h4>
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>{t("النوع")}</th><th>{t("الوصف")}</th><th className="num">{t("المبلغ")}</th><th /></tr>
              </thead>
              <tbody>
                {o.costs.length > 0 ? o.costs.map((c) => (
                  <tr key={c.id}>
                    <td>{COST_TYPE_LABEL[c.cost_type] ?? c.cost_type}</td>
                    <td>{c.description || "—"}</td>
                    <td className="num">{money(c.amount)}</td>
                    <td className="actions">
                      {canCosts && can("manufacturing.order.costs_delete") && (
                        <button className="btn-delete" onClick={() => setDeletingCost({ id: c.id, label: `${COST_TYPE_LABEL[c.cost_type] ?? c.cost_type} — ${money(c.amount)}` })}>
                          {t("حذف")}
                        </button>
                      )}
                    </td>
                  </tr>
                )) : (
                  <tr><td colSpan={4}><Empty>{t("لا توجد أجور أو أعباء مسجلة.")}</Empty></td></tr>
                )}
              </tbody>
            </table>
          </div>
          {canCosts && (
            <form onSubmit={addCost} style={{ display: "flex", gap: 8, alignItems: "flex-end", flexWrap: "wrap", marginTop: 8 }}>
              <label className="range-field">
                <span className="field-label">{t("النوع")}</span>
                <select value={costType} onChange={(e) => setCostType(e.target.value as "labor" | "overhead" | "subcontract")}>
                  <option value="labor">{t("أجور تشغيل")}</option>
                  <option value="overhead">{t("أعباء غير مباشرة")}</option>
                  {o.subcontractor_id && <option value="subcontract">{t("تكلفة تصنيع خارجي")}</option>}
                </select>
              </label>
              <label className="range-field">
                <span className="field-label">{t("المبلغ")}</span>
                <input type="number" min="0.01" step="0.01" value={costAmount} onChange={(e) => setCostAmount(e.target.value)} required style={{ width: 130 }} />
              </label>
              <label className="range-field">
                <span className="field-label">{t("الوصف")}</span>
                <input value={costDesc} onChange={(e) => setCostDesc(e.target.value)} maxLength={200} placeholder={t("اختياري")} style={{ width: 180 }} />
              </label>
              <button type="submit" className="btn btn-sm btn-primary" disabled={act.busy || !costAmount} style={{ marginBottom: 2 }}>
                {act.busy ? t("…") : t("+ إضافة")}
              </button>
            </form>
          )}

          {o.batches.length > 0 && (
            <>
              <h4 style={{ margin: "14px 0 6px" }}>{t("دفعات الإنتاج وفحص الجودة")}</h4>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr><th>{t("رقم الدفعة")}</th><th className="num">{t("الكمية")}</th><th className="num">{t("التكلفة")}</th><th>{t("الفحص")}</th><th>{t("إجراءات")}</th></tr>
                  </thead>
                  <tbody>
                    {o.batches.map((b) => (
                      <tr key={b.id}>
                        <td dir="ltr">{b.batch_no}</td>
                        <td className="num">{num(b.qty)}</td>
                        <td className="num">{money(b.cost)}</td>
                        <td>
                          <span className={`badge ${b.qc_status === "passed" ? "badge-confirmed" : b.qc_status === "rejected" ? "badge-cancelled" : "badge-draft"}`}>
                            {b.qc_status === "passed" ? t("معتمدة") : b.qc_status === "rejected" ? t("مرفوضة") : t("قيد الفحص")}
                          </span>
                          {b.qc_status === "rejected" && b.notes && <div className="muted" style={{ fontSize: 11 }}>{b.notes}</div>}
                        </td>
                        <td className="actions">
                          {b.qc_status === "pending" && canQc && (
                            <>
                              <button className="btn btn-sm" disabled={act.busy} onClick={() => void act.run(async () => {
                                await api.post(`/production-orders/${o.id}/batches/${b.id}/qc`, { result: "passed" });
                                order.reload();
                                onChanged();
                              })}>
                                {t("✔ اعتماد")}
                              </button>{" "}
                              <button className="btn btn-sm" style={{ color: "var(--danger)", borderColor: "var(--danger)" }} onClick={() => { setRejectingBatch({ id: b.id, batch_no: b.batch_no }); setRejectReason(""); }}>
                                {t("✖ رفض")}
                              </button>
                              <button className="btn-edit" onClick={() => setQcMeasure({ batchId: b.id, batchNo: b.batch_no })}>
                                {t("🧪 قياسات")}
                              </button>
                            </>
                          )}
                          {b.qc_status !== "pending" && <span className="muted">—</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}

          {qcMeasure && o && (
            <BatchQcMeasure productId={o.product_id} batchId={qcMeasure.batchId} batchNo={qcMeasure.batchNo} onClose={() => setQcMeasure(null)} />
          )}

          {o.status === "completed" && o.qty_produced > 0 && can("manufacturing.order.produce") && (
            <>
              <h4 style={{ margin: "14px 0 6px" }}>{t("مرتجع تامة الصنع (إعادة شغل)")}</h4>
              <form onSubmit={doFgReturn} style={{ display: "flex", gap: 8, alignItems: "flex-end", flexWrap: "wrap" }}>
                <label className="range-field">
                  <span className="field-label">{t("الكمية")}</span>
                  <input type="number" min="1" step="0.001" value={fgRetQty} onChange={(e) => setFgRetQty(e.target.value)} style={{ width: 110 }} />
                </label>
                <label className="range-field">
                  <span className="field-label">{t("الدفعة (اختياري)")}</span>
                  <input dir="ltr" value={fgRetBatch} onChange={(e) => setFgRetBatch(e.target.value)} placeholder={t("الافتراضي: آخر دفعة")} style={{ width: 150 }} />
                </label>
                <label className="range-field">
                  <span className="field-label">{t("السبب")}</span>
                  <input value={fgRetReason} onChange={(e) => setFgRetReason(e.target.value)} maxLength={200} placeholder={t("اختياري")} style={{ width: 160 }} />
                </label>
                <button type="submit" className="btn btn-sm" disabled={act.busy || !fgRetQty} style={{ marginBottom: 2 }}>
                  {act.busy ? t("…") : t("↩ إرجاع لإعادة الشغل")}
                </button>
                <small className="muted" style={{ fontSize: 11.5 }}>
                  {t("يعيد الكمية من المخزن إلى WIP (Dr WIP / Cr مخزون) لإعادة تشغيلها — يخصم لوط الدفعة.")}
                </small>
              </form>
            </>
          )}

          {o.status === "completed" && (
            <>
              <h4 style={{ margin: "14px 0 6px", display: "flex", alignItems: "center", gap: 10 }}>
                {t("تفكيك الانحرافات")}
                <button type="button" className="btn btn-sm" onClick={() => setShowVariances((v) => !v)}>
                  {showVariances ? t("إخفاء") : t("عرض")}
                </button>
              </h4>
              {showVariances && (
                <VariancesPanel orderId={orderId} />
              )}
            </>
          )}

          {children.data && children.data.length > 0 && (
            <>
              <h4 style={{ margin: "14px 0 6px" }}>{t("أوامر فرعية مرتبطة (تصنيع مرحلي)")}</h4>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr><th>{t("الرقم")}</th><th>{t("المكوّن المنتج")}</th><th className="num">{t("الكمية")}</th><th>{t("الحالة")}</th></tr>
                  </thead>
                  <tbody>
                    {children.data.map((c) => (
                      <tr key={c.id}>
                        <td dir="ltr">{c.code}</td>
                        <td>{c.product_name ?? `#${c.product_id}`}</td>
                        <td className="num">{num(c.qty_planned)}</td>
                        <td>{PRODUCTION_STATUS_LABEL[c.status]}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}

          <div className="card card-pad" style={{ marginTop: 14, display: "flex", gap: 24, flexWrap: "wrap" }}>
            <span>{t("الخامات: ")}<b>{money(materialsTotal)}</b></span>
            <span>{t("الأجور والأعباء: ")}<b>{money(costsTotal)}</b></span>
            <span>{t("إجمالي التكلفة: ")}<b style={{ fontSize: 15 }}>{money(totalCost)}</b></span>
            <span>{t("تكلفة الوحدة (من المخطط): ")}<b>{o.qty_planned ? money(totalCost / o.qty_planned) : "—"}</b></span>
            {o.std_unit_cost && <span>{t("القياسية: ")}<b>{money(o.std_unit_cost)}</b></span>}
          </div>
        </>
      ) : (
        <Loading />
      )}

      {progOp && (
        <Modal title={`${t("تقدم المرحلة")} — ${progOp.name}`} onClose={() => setProgOp(null)}>
          <form onSubmit={doOperationProgress}>
            {act.error && <Alert kind="error">{act.error}</Alert>}
            <p className="muted" style={{ margin: "0 0 10px", fontSize: 13 }}>
              {t("الهالك يُرحّل فورًا من WIP لمصروف الهالك، وأجور مركز التشغيل تُحمّل آليًا عند الارتباط.")}
            </p>
            <Field label={t("الكمية المنفذة")}>
              <input type="number" min="0" step="0.001" value={progDone} onChange={(e) => setProgDone(e.target.value)} required autoFocus />
            </Field>
            <Field label={t("كمية الهالك (اختياري)")}>
              <input type="number" min="0" step="0.001" value={progScrap} onChange={(e) => setProgScrap(e.target.value)} />
            </Field>
            <div className="form-actions">
              <button type="submit" className="btn btn-primary" disabled={act.busy}>{act.busy ? t("…") : t("تسجيل التقدم")}</button>
              <button type="button" className="btn" onClick={() => setProgOp(null)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}

      {rejectingBatch && (
        <Modal title={`${t("رفض الدفعة — ")}${rejectingBatch.batch_no}`} onClose={() => { setRejectingBatch(null); setRejectReason(""); }}>
          <form onSubmit={(e: FormEvent) => { e.preventDefault(); doReject(); }}>
            <Alert>{act.error}</Alert>
            <p className="muted" style={{ marginTop: 0, fontSize: 13 }}>
              {t("سيتم سحب الدفعة من مخزن الناتج وترحيل تكلفتها لمصروف الهالك.")}
            </p>
            <Field label={t("سبب الرفض")} hint={t("مطلوب — يظهر بجانب الدفعة")}>
              <textarea rows={2} value={rejectReason} onChange={(e) => setRejectReason(e.target.value)} required maxLength={200} autoFocus />
            </Field>
            <div className="form-actions">
              <button type="submit" className="btn-delete" disabled={act.busy || !rejectReason.trim()}>
                {act.busy ? t("…") : t("تأكيد الرفض")}
              </button>
              <button type="button" className="btn" onClick={() => { setRejectingBatch(null); setRejectReason(""); }}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}

      {deletingCost && (
        <Modal title={t("حذف تكلفة")} onClose={() => setDeletingCost(null)}>
          <p style={{ margin: "0 0 6px" }}>
            {t("حذف ")}<strong>{deletingCost.label}</strong>{t("؟ سيُعكس قيدها من WIP تلقائيًا.")}
          </p>
          <div className="form-actions" style={{ marginTop: 14 }}>
            <button className="btn-delete" disabled={act.busy} onClick={doDeleteCost}>
              {act.busy ? t("…") : t("نعم، حذف")}
            </button>
            <button type="button" className="btn" onClick={() => setDeletingCost(null)}>{t("إلغاء")}</button>
          </div>
        </Modal>
      )}
    </Modal>
  );
}
