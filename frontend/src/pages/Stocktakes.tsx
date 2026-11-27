import { useState, type FormEvent } from "react";
import { api } from "../api";
import { useAuth } from "../auth";
import { useI18n } from "../i18n";
import { dateTime, num } from "../format";
import { useAction, useFetch, usePagedList } from "../hooks";
import type { Product, Stocktake, Warehouse } from "../types";
import { Alert, Empty, Field, Loading, Lookup, Modal, PageHeader, Pager } from "../ui";

const STATUS: Record<Stocktake["status"], string> = { open: "مفتوح", review: "بانتظار الاعتماد", applied: "تم الاعتماد", cancelled: "ملغي" };

function NewDialog({ onClose, onDone }: { onClose: () => void; onDone: (id: number) => void }) {
  const warehouses = useFetch(
    () => api.get<Warehouse[]>("/warehouses?is_active=true&limit=500").then((ws) => ws.filter((w) => !w.is_transit)),
    "st-wh",
  );
  const [wh, setWh] = useState("");
  const [notes, setNotes] = useState("");
  const [blind, setBlind] = useState(false);
  const act = useAction();
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void act.run(async () => {
      const s = await api.post<Stocktake>("/stocktakes", { warehouse_id: Number(wh), notes: notes || null, mode: blind ? "blind" : "open" });
      onDone(s.id);
    });
  };
  return (
    <Modal title="جرد جديد" onClose={onClose}>
      <form onSubmit={submit}>
        <Alert>{act.error || warehouses.error}</Alert>
        <Field label="المخزن" hint="يُعدّ مخزن واحد في كل مرة، وتُقارن الكميات counted بما يخصه فقط.">
          <select value={wh} required onChange={(e) => setWh(e.target.value)} aria-label="مخزن الجرد">
            <option value="">— اختر المخزن —</option>
            {warehouses.data?.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="نمط الجرد" hint={blind ? "جرد أعمي: العدّاد لا يرى أرصدة النظام إطلاقًا — تظهر الفروق بعد رفع الجرد للاعتماد فقط." : "الجرد العادي يعرض رصيد النظام بجانب خانة العد."}>
          <select value={blind ? "blind" : "open"} onChange={(e) => setBlind(e.target.value === "blind")} aria-label="نمط الجرد">
            <option value="open">عادي (يظهر رصيد النظام)</option>
            <option value="blind">أعمي (بدون رصيد النظام — يمنع التلويث)</option>
          </select>
        </Field>
        <Field label="ملاحظات">
          <input value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        <div className="actions">
          <button type="submit" className="btn btn-primary" disabled={act.busy || !wh}>إنشاء ورقة الجرد</button>
          <button type="button" className="btn" onClick={onClose}>إلغاء</button>
        </div>
      </form>
    </Modal>
  );
}

function DetailDialog({ id, onClose, onChanged }: { id: number; onClose: () => void; onChanged: () => void }) {
  const { isManager } = useAuth();
  const data = useFetch(() => api.get<Stocktake>(`/stocktakes/${id}`), `st-${id}`);
  const [draft, setDraft] = useState<Record<number, string>>({});
  const [confirmApply, setConfirmApply] = useState(false);
  const [editing, setEditing] = useState(false);
  const act = useAction();
  const s = data.data;
  const open = s?.status === "open";
  const review = s?.status === "review";
  const blindOpen = s?.mode === "blind" && open;
  const dl = useAction();

  const shown = (productId: number, saved: number | null) => (productId in draft ? draft[productId] : saved === null ? "" : String(saved));
  const dirty = Object.keys(draft).length > 0;
  const bad = Object.values(draft).some((v) => v !== "" && (!/^\d+$/.test(v)));

  const save = () =>
    act.run(async () => {
      await api.put<Stocktake>(`/stocktakes/${id}/counts`, {
        counts: Object.entries(draft).map(([pid, v]) => ({ product_id: Number(pid), counted_qty: v === "" ? null : Number(v) })),
      });
      setDraft({});
      data.reload();
      onChanged();
    });
  const call = (path: string) =>
    act.run(async () => {
      await api.post<Stocktake>(`/stocktakes/${id}/${path}`);
      setConfirmApply(false);
      data.reload();
      onChanged();
    });

  return (
    <Modal title={`جرد #${id}${s?.warehouse_name ? ` — ${s.warehouse_name}` : ""}`} onClose={onClose} wide>
      <Alert>{act.error || data.error || dl.error}</Alert>
      {data.loading && !s ? (
        <Loading />
      ) : (
        s && (
          <>
            <p className="muted">
              {STATUS[s.status]} · {s.mode === "blind" ? "🔒 جرد أعمي" : "جرد عادي"} · أنشأه {s.username ?? "—"} · {dateTime(s.created_at)} · تم عدّ {num(s.lines_counted)} من {num(s.lines_total)} · الفروق: {num(s.lines_with_difference)}
            </p>
            <div className="table-wrap" style={{ maxHeight: "50vh", overflow: "auto" }}>
              <table>
                <thead>
                  <tr>
                    <th>الكود</th>
                    <th>الصنف</th>
                    <th className="num">كمية النظام</th>
                    <th className="num">counted</th>
                    <th className="num">الفرق</th>
                  </tr>
                </thead>
                <tbody>
                  {s.lines?.map((l) => {
                    const v = shown(l.product_id, l.counted_qty);
                    const sys = l.system_qty;
                    const diff = v === "" || !/^\d+$/.test(v) || sys === null ? null : Number(v) - sys;
                    return (
                      <tr key={l.product_id}>
                        <td dir="ltr">{l.sku}</td>
                        <td>{l.product_name}</td>
                        <td className="num">{sys === null ? "—" : num(sys)}</td>
                        <td className="num">
                          {open || editing ? (
                            <input
                              type="number"
                              min="0"
                              step="1"
                              style={{ width: 90 }}
                              value={v}
                              aria-label={`counted ${l.product_name}`}
                              onChange={(e) => setDraft((d) => ({ ...d, [l.product_id]: e.target.value }))}
                            />
                          ) : l.counted_qty === null ? (
                            "—"
                          ) : (
                            num(l.counted_qty)
                          )}
                        </td>
                        <td className="num" style={diff ? { color: diff < 0 ? "#b42318" : "#1a7f37", fontWeight: 600 } : undefined}>
                          {diff === null ? "" : diff > 0 ? `+${diff}` : diff}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {blindOpen && (
              <Alert kind="info">جرد أعمي — رصيد النظام والفروق مخفيان حتى رفع الجرد للاعتماد، فلا يتأثر العدّاد بما «يجب» أن يجده.</Alert>
            )}
            {open && (
              <Field label="إضافة صنف" hint="ابحث عن صنف لإضافته للجرد (حتى لو كانت كميته 0 في النظام).">
                <Lookup<Product>
                  path="/products"
                  params={{ is_active: true, limit: 500 }}
                  value={null}
                  onChange={(p) => {
                    if (!p) return;
                    void act.run(async () => {
                      await api.post(`/stocktakes/${id}/lines`, { product_id: p.id });
                      data.reload();
                      onChanged();
                    });
                  }}
                  label={(p) => `${p.name} (${p.sku})`}
                  text={(p) => p.name}
                  placeholder="ابحث عن صنف…"
                />
              </Field>
            )}
            {confirmApply && (
              <Alert kind="info">
                سيتم تطبيق فروق {num(s.lines_with_difference)} صنف على أرصدة المخزون، ولا يمكن التراجع. هل تؤكد الاعتماد؟{" "}
                <button className="btn btn-sm btn-primary" disabled={act.busy} onClick={() => void call("apply")}>
                  نعم، اعتمد
                </button>{" "}
                <button className="btn btn-sm" onClick={() => setConfirmApply(false)}>
                  لا
                </button>
              </Alert>
            )}
            <div className="actions" style={{ marginTop: 12 }}>
              {open && (
                <button className="btn btn-primary" disabled={act.busy || !dirty || bad} onClick={() => void save()}>
                  حفظ الكميات counted
                </button>
              )}
              {open && (
                <button className="btn btn-success" disabled={act.busy || dirty || s.lines_counted === 0} title={dirty ? "احفظ الكميات أولاً" : undefined} onClick={() => void call("submit")}>
                  📤 رفع لاعتماد الفروق
                </button>
              )}
              {review && isManager && (
                <button className="btn" disabled={act.busy || dirty} onClick={() => setConfirmApply(true)}>
                  ✅ اعتماد الفروق
                </button>
              )}
              {review && isManager && (
                <button className="btn btn-danger" disabled={act.busy} onClick={() => {
                  const reason = prompt("سبب الإعادة للعد (اختياري):") ?? undefined;
                  void act.run(async () => {
                    await api.post<Stocktake>(`/stocktakes/${id}/review-reject${reason ? `?reason=${encodeURIComponent(reason)}` : ""}`);
                    data.reload();
                    onChanged();
                  });
                }}>
                  ↩ إعادة للعد
                </button>
              )}
              {s.status === "applied" && isManager && !editing && (
                <button className="btn" onClick={() => setEditing(true)}>
                  edit (after approval)
                </button>
              )}
              {editing && (
                <>
                  <button className="btn btn-primary" disabled={act.busy || Object.keys(draft).length === 0} onClick={() => void act.run(async () => {
                    await api.post(`/stocktakes/${id}/adjust`, {
                      counts: Object.entries(draft).map(([pid, v]) => ({ product_id: Number(pid), counted_qty: v === "" ? null : Number(v) })),
                    });
                    setEditing(false);
                    setDraft({});
                    data.reload();
                    onChanged();
                  })}>
                    تطبيق التسوية
                  </button>
                  <button className="btn" onClick={() => { setEditing(false); setDraft({}); }}>
                    إلغاء
                  </button>
                </>
              )}

              {open && (
                <button className="btn" disabled={act.busy} onClick={() => void call("cancel")}>
                  إلغاء الجرد
                </button>
              )}
              <button className="btn" disabled={dl.busy} onClick={() => void dl.run(() => api.download(`/stocktakes/${id}/xlsx`, `stocktake-${id}.xlsx`))}>
                ⬇ ورقة Excel
              </button>
              <button className="btn-print pill-lg" onClick={() => {
                if (!s) return;
                const f = document.createElement("iframe"); f.style.cssText = "position:fixed;right:0;bottom:0;border:0;width:0;height:0;"; document.body.appendChild(f); const w = f.contentWindow;
                if (!w) return;
                const rowsHtml = (s.lines ?? []).map((l) => `
                  <tr>
                    <td>${l.sku ?? ""}</td>
                    <td>${l.product_name ?? ""}</td>
                    <td>${l.system_qty === null ? "—" : num(l.system_qty)}</td>
                    <td>${l.counted_qty === null ? "—" : num(l.counted_qty)}</td>
                    <td>${l.difference === null ? "—" : (l.difference > 0 ? `+${l.difference}` : l.difference)}</td>
                  </tr>`).join("");
                w.document.write(`<!doctype html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>جرد #${id}</title>
                  <style>
                    body { font-family: Tahoma, Arial, sans-serif; padding: 16px; }
                    h1 { text-align: center; }
                    table { width: 100%; border-collapse: collapse; }
                    th, td { border: 1px solid #999; padding: 6px 8px; text-align: center; }
                    th { background: #eee; }
                  </style></head><body>
                  <h1>جرد #${id} — ${s.warehouse_name ?? "كل المخازن"}</h1>
                  <p style="text-align:center;">${STATUS[s.status]} · ${dateTime(s.created_at)} · تم عدّ ${num(s.lines_counted)} من ${num(s.lines_total)} · variances: ${num(s.lines_with_difference)}</p>
                  <table>
                    <thead><tr>
                      <th>الكود</th><th>الصنف</th><th>كمية النظام</th><th>counted</th><th>الفرق</th>
                    </tr></thead>
                    <tbody>${rowsHtml}</tbody>
                  </table>
                  </body></html>`);
                w.document.close(); w.focus(); setTimeout(() => { try { w.print(); } catch { /* ignore */ } }, 400); w.addEventListener("afterprint", () => setTimeout(() => f.remove(), 500)); setTimeout(() => f.remove(), 120000);
              }}>
                طباعة
              </button>
            </div>
          </>
        )
      )}
    </Modal>
  );
}

export default function Stocktakes() {
  const { t } = useI18n();
  const list = usePagedList<Stocktake>("/stocktakes", {});
  const [creating, setCreating] = useState(false);
  const [viewId, setViewId] = useState<number | null>(null);
  return (
    <>
      <PageHeader title={t("stocktakes.title")}>
        {list.data && list.data.length > 0 && (
          <button className="btn" onClick={() => {
            const f = document.createElement("iframe"); f.style.cssText = "position:fixed;right:0;bottom:0;border:0;width:0;height:0;"; document.body.appendChild(f); const w = f.contentWindow;
            if (!w) return;
            const rowsHtml = (list.data ?? []).map((s) => `
              <tr>
                <td>#${s.id}</td>
                <td>${dateTime(s.created_at)}</td>
                <td>${s.warehouse_name ?? t("common.all")}</td>
                <td>${STATUS[s.status]}</td>
                <td>${num(s.lines_counted)} / ${num(s.lines_total)}</td>
                <td>${num(s.lines_with_difference)}</td>
              </tr>`).join("");
            w.document.write(`<!doctype html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>${t("stocktakes.title")}</title>
              <style>
                body { font-family: Tahoma, Arial, sans-serif; padding: 16px; }
                h1 { text-align: center; }
                table { width: 100%; border-collapse: collapse; }
                th, td { border: 1px solid #999; padding: 6px 8px; text-align: center; }
                th { background: #eee; }
              </style></head><body>
              <h1>قائمة عمليات الجرد</h1>
              <table>
                <thead><tr>
                  <th>number</th><th>date</th><th>warehouse</th><th>status</th><th>counted</th><th>variances</th>
                </tr></thead>
                <tbody>${rowsHtml}</tbody>
              </table>
                            </body></html>`);
            w.document.close(); w.focus(); setTimeout(() => { try { w.print(); } catch { /* ignore */ } }, 400); w.addEventListener("afterprint", () => setTimeout(() => f.remove(), 500)); setTimeout(() => f.remove(), 120000);
          }}>
            {t("stocktakes.print")}
          </button>
        )}
        <button className="btn btn-primary" onClick={() => setCreating(true)}>
          {t("stocktakes.new")}
        </button>
      </PageHeader>
      <Alert>{list.error}</Alert>
      <div className="card table-wrap">
        {list.loading && !list.data ? (
          <Loading />
        ) : list.data && list.data.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>number</th>
                <th>date</th>
                <th>warehouse</th>
                <th>status</th>
                <th className="num">counted</th>
                <th className="num">variances</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {list.data.map((s) => (
                <tr key={s.id}>
                  <td>#{s.id}</td>
                  <td>{dateTime(s.created_at)}</td>
                  <td>{s.warehouse_name ?? "كل المخازن"}</td>
                  <td>{STATUS[s.status]}</td>
                  <td className="num">
                    {num(s.lines_counted)} / {num(s.lines_total)}
                  </td>
                  <td className="num">{num(s.lines_with_difference)}</td>
                  <td className="actions">
                    <button className="btn btn-sm" onClick={() => setViewId(s.id)}>
                      open
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{t("stocktakes.empty")}</Empty>
        )}
        <Pager list={list} />
      </div>
      {creating && (
        <NewDialog
          onClose={() => setCreating(false)}
          onDone={(id) => {
            setCreating(false);
            list.reload();
            setViewId(id);
          }}
        />
      )}
      {viewId !== null && <DetailDialog id={viewId} onClose={() => setViewId(null)} onChanged={list.reload} />}
    </>
  );
}
