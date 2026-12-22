import { useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import { useI18n } from "../i18n";
import { dateTime, num } from "../format";
import { useAction, useFetch, usePagedList } from "../hooks";
import type { Product, StockTransfer, Warehouse } from "../types";
import { Alert, Empty, Field, Loading, Lookup, Modal, PageHeader, Pager } from "../ui";
import { toast } from "../toast";

interface Line {
  product: Product;
  quantity: string;
}

function validQuantity(value: string, rejected = 0) {
  const n = Number(value);
  return n > 0 && n + rejected >= 1 && n + rejected < 1e9 && Number(n.toFixed(3)) === n;
}

function Tracking({ transfer, pid }: { transfer: StockTransfer; pid: number }) {
  const trace = transfer.traces?.find(x => x.product_id === pid);
  if (!trace) return null;
  return <div className="muted" style={{ maxWidth: 320, whiteSpace: "normal", overflowWrap: "anywhere" }}>
    {trace.allocations.map((part, index) => {
      return <div key={index}>
        <bdi>{part.lot_code || "بدون لوط"}</bdi> · {num(Number(part.quantity))}
        {" · مقبول "}{num(Number(part.accepted))}{" · مرتجع "}{num(Number(part.rejected))}
        {part.serials.length > 0 && <div>الأرقام حسب ترتيب الاستلام {part.serials.map((sn, n) =>
          <span key={sn}> <bdi>{sn}</bdi> ({part.outcomes[n] === "accepted" ? "مقبول" : part.outcomes[n] === "rejected" ? "مرتجع" : "بالطريق"}) </span>)}</div>}
      </div>;
    })}
  </div>;
}

function canEditTransfer(tr: StockTransfer) {
  if (tr.traces?.length) return false;
  if (tr.status === "completed") return tr.items.some(i => i.quantity > (i.rejected_quantity ?? 0));
  return tr.status === "in_transit" && tr.items.every(i => !i.received_quantity && !i.rejected_quantity);
}

function NewTransfer({ onClose, onDone }: { onClose: () => void; onDone: (t: StockTransfer) => void }) {
  const warehouses = useFetch(() => api.get<Warehouse[]>("/warehouses?is_active=true&limit=500"), "tr-wh");
  const { t } = useI18n();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<Line[]>([]);
  const [picked, setPicked] = useState<Product | null>(null);
  const act = useAction();
  const opsWarehouses = (warehouses.data ?? []).filter((w) => !w.is_transit); // العابر ليس مصدرًا أو هدفًا

  const have = (p: Product) => p.warehouse_available_to_issue ?? p.warehouse_quantity ?? 0;
  const over = lines.filter((l) => Number(l.quantity) > have(l.product));
  const valid =
    !!from &&
    !!to &&
    from !== to &&
    lines.length > 0 &&
    lines.every((l) => validQuantity(l.quantity)) &&
    over.length === 0;

  const addPicked = (p: Product | null) => {
    setPicked(null);
    if (!p) return;
    setLines((ls) => (ls.some((l) => l.product.id === p.id) ? ls : [...ls, { product: p, quantity: "1" }]));
  };
  const changeFrom = (v: string) => {
    setFrom(v);
    setLines([]); // available quantities belong to the source warehouse
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void act.run(async () => {
      const t = await api.post<StockTransfer>("/stock-transfers", {
        from_warehouse_id: Number(from),
        to_warehouse_id: Number(to),
        notes: notes || null,
        items: lines.map((l) => ({ product_id: l.product.id, quantity: Number(l.quantity) })),
      });
      onDone(t);
    });
  };

  return (
    <Modal title={t("تحويل بين المخازن")} onClose={onClose} wide>
      <form onSubmit={submit}>
        <Alert>{act.error || warehouses.error}</Alert>
        <div className="grid-2">
          <Field label={t("transfers.from") + " " + t("common.warehouse")}>
            <select value={from} onChange={(e) => changeFrom(e.target.value)} aria-label={t("transfers.from")} required>
              <option value="">— {t("common.none")} —</option>
              {opsWarehouses.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label={t("إلى مخزن")}>
            <select value={to} onChange={(e) => setTo(e.target.value)} aria-label={t("إلى مخزن")} required>
              <option value="">{t("— اختر —")}</option>
              {opsWarehouses
                .filter((w) => String(w.id) !== from)
                .map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name}
                  </option>
                ))}
            </select>
          </Field>
        </div>
        {from && (
          <Field label={t("إضافة صنف")} hint={t("تظهر الكمية المتاحة في المخزن المصدر.")}>
            <Lookup<Product>
              key={`${from}-${lines.length}`}
              path="/products"
              params={{ is_active: true, stock_warehouse_id: Number(from) }}
              value={picked}
              onChange={addPicked}
              label={(p) => `${p.name} (${p.sku}) — ${t("متاح ")}${num(p.warehouse_quantity ?? 0)}`}
              text={(p) => p.name}
              placeholder={t("ابحث عن صنف…")}
            />
          </Field>
        )}
        {lines.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("الصنف")}</th>
                  <th className="num">{t("المتاح")}</th>
                  <th className="num">{t("الكمية")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {lines.map((l) => (
                  <tr key={l.product.id}>
                    <td>
                      {l.product.name}{" "}
                      <span className="muted" dir="ltr">
                        {l.product.sku}
                      </span>
                    </td>
                    <td className="num">{num(have(l.product))}</td>
                    <td className="num">
                      <input
                        type="number"
                        min="1"
                        step="0.001"
                        style={{ width: 90 }}
                        value={l.quantity}
                        aria-label={`${t("كمية ")}${l.product.name}`}
                        onChange={(e) => setLines((ls) => ls.map((x) => (x.product.id === l.product.id ? { ...x, quantity: e.target.value } : x)))}
                      />
                      {Number(l.quantity) > have(l.product) && <div className="muted">{t("المتاح ")}{num(have(l.product))}{t(" فقط")}</div>}
                    </td>
                    <td>
                      <button type="button" className="btn btn-sm" onClick={() => setLines((ls) => ls.filter((x) => x.product.id !== l.product.id))}>
                        delete
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <Field label={t("ملاحظات")}>
          <input value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        <p className="muted">{t("تُحوّل القيمة الدفترية بالتكلفة، دون تغيير صافي قيمة المخزون.")}</p>
        <div className="actions">
          <button type="submit" className="btn btn-primary" disabled={!valid || act.busy}>
            {t("تنفيذ التحويل")}
          </button>
          <button type="button" className="btn" onClick={onClose}>
            إلغاء
          </button>
        </div>
      </form>
    </Modal>
  );
}

function EditTransfer({ t: trf, onClose, onDone }: { t: StockTransfer; onClose: () => void; onDone: () => void }) {
  const { t } = useI18n();
  const warehouses = useFetch(() => api.get<Warehouse[]>("warehouses?is_active=true&limit=500"), "edit-tr-wh");
  const [from, setFrom] = useState(String(trf.from_warehouse_id));
  const [to, setTo] = useState(String(trf.to_warehouse_id));
  const [notes, setNotes] = useState(trf.notes ?? "");
  const returned = new Map(trf.items.map(i => [i.product_id, i.rejected_quantity ?? 0]));
  const hasReturns = trf.items.some(i => (i.rejected_quantity ?? 0) > 0);
  // Use the document itself, including inactive products and items outside the lookup page.
  const [lines, setLines] = useState<{ product: Pick<Product, "id" | "name" | "sku">; quantity: string }[]>(() =>
    trf.items.flatMap(i => {
      const qty = Number((i.quantity - (i.rejected_quantity ?? 0)).toFixed(3));
      return qty > 0 ? [{
        product: { id: i.product_id, name: i.product_name ?? String(i.product_id), sku: i.sku ?? "" },
        quantity: String(qty),
      }] : [];
    }),
  );
  const [picked, setPicked] = useState<Product | null>(null);
  const act = useAction();
  const opsWarehouses = (warehouses.data ?? []).filter((w) => !w.is_transit);

  const valid =
    !!from && !!to && from !== to && lines.length > 0 &&
    lines.every((l) => validQuantity(l.quantity, returned.get(l.product.id)));

  const addPicked = (p: Product | null) => {
    setPicked(null);
    if (!p) return;
    setLines((ls) => (ls.some((l) => l.product.id === p.id) ? ls : [...ls, { product: p, quantity: "1" }]));
  };
  const changeFrom = (v: string) => { setFrom(v); };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!valid) return;
    void act.run(async () => {
      await api.put(`/stock-transfers/${trf.id}/edit`, {
        from_warehouse_id: Number(from),
        to_warehouse_id: Number(to),
        notes: notes || null,
        items: lines.map((l) => ({ product_id: l.product.id, quantity: Number(l.quantity) })),
      });
      toast(`${t("تم تحديث التحويل")} TR-${trf.id} ${t("بنفس الرقم")}`);
      onDone();
    });
  };

  return (
    <Modal title={`✏️ ${t("تحويل ")}TR-${trf.id}`} onClose={onClose} wide>
      <form onSubmit={submit}>
        <Alert>{act.error || warehouses.error}</Alert>
        {/* شارة وضع التعديل — الحفظ يحدّث نفس التحويل ولا ينشئ جديدًا */}
        <Alert kind="info">
          ✏️ {t("وضع تعديل التحويل")} TR-{trf.id} — {t("الحفظ يحدّثه بنفس الرقم")}
        </Alert>
        {hasReturns && <Alert kind="info">{t("عدّل المقبول فقط. يحتفظ التحويل بالكميات المرفوضة ومخازنها.")}</Alert>}
            <div className="grid-2">
              <Field label={t("من مخزن")}>
                <select disabled={hasReturns} value={from} onChange={(e) => changeFrom(e.target.value)} required>
                  <option value="">{t("— اختر —")}</option>
                  {opsWarehouses.map((w) => (<option key={w.id} value={w.id}>{w.name}</option>))}
                </select>
              </Field>
              <Field label={t("إلى مخزن")}>
                <select disabled={hasReturns} value={to} onChange={(e) => setTo(e.target.value)} required>
                  <option value="">{t("— اختر —")}</option>
                  {opsWarehouses.filter((w) => String(w.id) !== from).map((w) => (<option key={w.id} value={w.id}>{w.name}</option>))}
                </select>
              </Field>
            </div>
            <Field label={t("إضافة صنف")}>
              <Lookup<Product>
                key={`${from}-${lines.length}`}
                path="/products"
                params={{ is_active: true, ...(from ? { stock_warehouse_id: Number(from) } : {}) }}
                value={picked}
                onChange={addPicked}
                label={(p) => `${p.name} (${p.sku}) — ${t("متاح ")}${num(p.warehouse_quantity ?? 0)}`}
                text={(p) => p.name}
                placeholder={t("ابحث عن صنف…")}
              />
            </Field>
            {lines.length > 0 && (
              <div className="table-wrap">
                <table>
                  <thead><tr><th>{t("الصنف")}</th><th className="num">{hasReturns ? t("المقبول") : t("الكمية")}</th><th /></tr></thead>
                  <tbody>
                    {lines.map((l) => (
                      <tr key={l.product.id}>
                        <td>{l.product.name} ({l.product.sku})</td>
                        <td className="num">
                          <input type="number" min="0.001" step="0.001" style={{ width: 90 }} value={l.quantity}
                            onChange={(e) => setLines((ls) => ls.map((x) => x.product.id === l.product.id ? { ...x, quantity: e.target.value } : x))} />
                        </td>
                        <td className="actions">
                          <button type="button" className="btn btn-sm btn-danger" onClick={() => setLines((ls) => ls.filter((x) => x.product.id !== l.product.id))}>delete</button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <Field label={t("ملاحظات")}><input value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
            <div className="actions">
              <button type="submit" className="btn btn-primary" disabled={!valid || act.busy}>{t("transfers.saveEdits")}</button>
              <button type="button" className="btn" onClick={onClose}>إلغاء</button>
            </div>
      </form>
    </Modal>
  );
}
function ViewTransfer({ t: trf, onClose, onApprove, onReject, onEdit, onDelete, onReceive, onCancelTransit }: { t: StockTransfer; onClose: () => void; onApprove?: (t: StockTransfer) => void; onReject?: (t: StockTransfer) => void; onEdit?: (t: StockTransfer) => void; onDelete?: (t: StockTransfer) => void; onReceive?: (t: StockTransfer) => void; onCancelTransit?: (t: StockTransfer) => void }) {
  const { t } = useI18n();
  const dl = useAction();

  return (
    <Modal title={`${t("تحويل ")}TR-${trf.id}`} onClose={onClose} wide>
      <Alert>{dl.error}</Alert>
      <p>
        {t("من ")}<b>{trf.from_warehouse_name}</b>{t(" إلى ")}<b>{trf.to_warehouse_name}</b> · {dateTime(trf.created_at)} · {trf.username ?? "—"}
      </p>
      <p className="muted">{t("التقييم المحاسبي بالتكلفة الدفترية")}{trf.booked_value != null && trf.status === "in_transit" ? ` · ${t("مخزون تحت النقل: ")}${num(Number(trf.booked_value))}` : ""}</p>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>{t("الكود")}</th>
              <th>{t("الصنف")}</th>
              <th className="num">{t("الكمية")}</th>
              <th className="num">{t("المُستلم")}</th>
              <th className="num">{t("المرفوض")}</th>
              <th className="num">{t("في الطريق")}</th>
            </tr>
          </thead>
          <tbody>
            {trf.items.map((i) => {
              const received = i.received_quantity ?? 0;
              const rejected = i.rejected_quantity ?? 0;
              return (
                <tr key={i.product_id}>
                  <td dir="ltr">{i.sku}</td>
                  <td>{i.product_name}<Tracking transfer={trf} pid={i.product_id} /></td>
                  <td className="num">{num(i.quantity)}</td>
                  <td className="num" style={{ fontWeight: received > 0 ? 700 : 400 }}>{num(received)}</td>
                  <td className="num">{num(rejected)}</td>
                  <td className="num">{num(Number((i.quantity - received - rejected).toFixed(3)))}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {trf.notes && <p className="muted">{t("ملاحظات: ")}{trf.notes}</p>}
      {trf.rejection_reason && <p className="muted" style={{ color: "var(--danger)" }}>{t("سبب الرفض: ")}{trf.rejection_reason}</p>}
      <div className="actions">
        {trf.status === "pending" && onApprove && (
          <button className="btn btn-primary" onClick={() => onApprove(trf)}>
            {t("اعتماد")}
          </button>
        )}
        {trf.status === "pending" && onReject && (
          <button className="btn btn-danger" onClick={() => onReject(trf)}>
            {t("رفض")}
          </button>
        )}
        {trf.status === "in_transit" && onReceive && (
          <button className="btn btn-primary" onClick={() => onReceive(trf)}>
            📦 {t("استلام التحويل")}
          </button>
        )}
        {trf.status === "in_transit" && onCancelTransit && (
          <button className="btn btn-danger" onClick={() => onCancelTransit(trf)}>
            {t("إلغاء وإرجاع للمصدر")}
          </button>
        )}
        {canEditTransfer(trf) && onEdit && (
          <button className="btn-edit pill-lg" onClick={() => onEdit(trf)}>
            {t("تعديل")}
          </button>
        )}
        <button className="btn" disabled={dl.busy} onClick={() => void dl.run(() => api.download(`/stock-transfers/${trf.id}/pdf`, `transfer-TR-${trf.id}.pdf`))}>
          {t("⬇ سند التحويل PDF")}
        </button>
        <button className="btn-print pill-lg" disabled={dl.busy} onClick={() => void dl.run(() => api.printPdf(`/stock-transfers/${trf.id}/pdf`))}>
          {t("طباعة")}
        </button>
        {!trf.traces?.length && trf.status === "completed" && onDelete && (
          <button className="btn btn-danger" disabled={dl.busy} onClick={() => onDelete(trf)}>
            {t("common.delete")}
          </button>
        )}
      </div>
    </Modal>
  );
}

export default function Transfers() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { isManager, user } = useAuth();
  const { t } = useI18n();
  const [statusFilter, setStatusFilter] = useState(searchParams.get("status") ?? "");
  // فلاتر البحث: من مخزن / إلى مخزن / من تاريخ إلى تاريخ
  const [fromWh, setFromWh] = useState("");
  const [toWh, setToWh] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [printing, setPrinting] = useState(false);
  const warehouses = useFetch(() => api.get<Warehouse[]>("/warehouses?limit=500"), "tr-wh-list");
  const whList = warehouses.data ?? [];
  // keep URL in sync when filter changes
  // (simple: update on change)
  const pending = useFetch(() => (isManager ? api.get<{ count: number }>("/stock-transfers/pending-count") : Promise.resolve({ count: 0 })), "pending-transfers");
  const pendingCount = pending.data?.count ?? 0;
  const list = usePagedList<StockTransfer>("/stock-transfers", {
    status: statusFilter || undefined,
    from_warehouse_id: fromWh || undefined,
    to_warehouse_id: toWh || undefined,
    date_from: dateFrom || undefined,
    date_to: dateTo || undefined,
  });
  const [creating, setCreating] = useState(false);
  const [view, setView] = useState<StockTransfer | null>(null);
  const [editing, setEditing] = useState<StockTransfer | null>(null);
  const [receiving, setReceiving] = useState<StockTransfer | null>(null);
  const act = useAction();

  const approve = (trf: StockTransfer) => {
    void act.run(async () => {
      await api.post(`/stock-transfers/${trf.id}/approve`);
      list.reload();
      if (view?.id === trf.id) setView(null);
    });
  };
  const reject = (trf: StockTransfer) => {
    const reason = prompt(t("transfers.rejectionReason") + t(" (اختياري):")) ?? undefined;
    void act.run(async () => {
      await api.post(`/stock-transfers/${trf.id}/reject${reason ? `?reason=${encodeURIComponent(reason)}` : ""}`);
      list.reload();
      if (view?.id === trf.id) setView(null);
    });
  };
  const remove = (trf: StockTransfer) => {
    if (!confirm(`${t("common.delete")} TR-${trf.id}؟`)) return;
    void act.run(async () => {
      await api.del(`/stock-transfers/${trf.id}`);
      list.reload();
    });
  };
  const cancelTransit = (trf: StockTransfer) => {
    if (!confirm(t("إلغاء التحويل العابر؟ الكمية المتبقية في الطريق تعود إلى المخزن المصدر بقيد عكسي."))) return;
    void act.run(async () => {
      await api.post(`/stock-transfers/${trf.id}/cancel`);
      list.reload();
      if (view?.id === trf.id) setView(null);
    });
  };

  const statusLabelOf = (s: StockTransfer["status"]) => {
    const map: Record<string, string> = {
      pending: t("transfers.pending"),
      in_transit: t("في الطريق"),
      completed: t("مكتمل"),
      approved: t("transfers.approved"),
      rejected: t("transfers.rejected"),
      cancelled: t("ملغي"),
    };
    return map[s] ?? s;
  };

  const statusBadge = (s: StockTransfer["status"]) => {
    const map: Record<string, { label: string; cls: string }> = {
      pending: { label: t("transfers.pending"), cls: "badge badge-warn" },
      in_transit: { label: t("في الطريق"), cls: "badge badge-warn" },
      completed: { label: t("مكتمل"), cls: "badge badge-ok" },
      approved: { label: t("transfers.approved"), cls: "badge badge-ok" },
      rejected: { label: t("transfers.rejected"), cls: "badge badge-off" },
      cancelled: { label: t("ملغي"), cls: "badge badge-off" },
    };
    const v = map[s] ?? { label: s, cls: "badge" };
    return <span className={v.cls}>{v.label}</span>;
  };

  // طباعة القائمة الحالية بكل فلاترها (يجلب حتى 1000 تحويل مطابق)
  const printList = async () => {
    setPrinting(true);
    try {
      const sp = new URLSearchParams();
      if (statusFilter) sp.set("status", statusFilter);
      if (fromWh) sp.set("from_warehouse_id", fromWh);
      if (toWh) sp.set("to_warehouse_id", toWh);
      if (dateFrom) sp.set("date_from", dateFrom);
      if (dateTo) sp.set("date_to", dateTo);
      sp.set("limit", "1000");
      const rows = await api.get<StockTransfer[]>(`/stock-transfers?${sp.toString()}`);
      const whName = (id: string) => whList.find((w) => String(w.id) === id)?.name ?? "—";
      const bits: string[] = [];
      if (statusFilter) bits.push(t("transfers.status") + ": " + statusLabelOf(statusFilter as StockTransfer["status"]));
      if (fromWh) bits.push(t("transfers.from") + ": " + whName(fromWh));
      if (toWh) bits.push(t("transfers.to") + ": " + whName(toWh));
      if (dateFrom) bits.push(t("من تاريخ") + " " + dateFrom);
      if (dateTo) bits.push(t("إلى تاريخ") + " " + dateTo);
      const rowsHtml = rows.map((trf) => `
            <tr>
              <td>TR-${trf.id}</td>
              <td>${dateTime(trf.created_at)}</td>
              <td>${trf.from_warehouse_name}</td>
              <td>${trf.to_warehouse_name}</td>
              <td class="num">${num(trf.items.length)}</td>
              <td>${statusLabelOf(trf.status)}</td>
              <td>${trf.username ?? "—"}</td>
            </tr>`).join("");
      const f = document.createElement("iframe"); f.style.cssText = "position:fixed;right:0;bottom:0;border:0;width:0;height:0;"; document.body.appendChild(f); const w = f.contentWindow;
      if (!w) return;
      w.document.write(`<!doctype html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>${t("transfers.title")}</title>
            <style>
              body { font-family: Tahoma, Arial, sans-serif; padding: 16px; }
              h1 { text-align: center; font-size: 20px; }
              h2 { text-align: center; font-weight: normal; font-size: 13px; color: #444; }
              table { width: 100%; border-collapse: collapse; margin-top: 12px; }
              th, td { border: 1px solid #999; padding: 6px 8px; text-align: center; font-size: 12px; }
              th { background: #eee; }
            </style></head><body>
            <h1>${t("transfers.title")}</h1>
            ${bits.length ? `<h2>${bits.join(" · ")}</h2>` : ""}
            <table>
              <thead><tr>
                <th>number</th><th>${t("common.date") ?? "التاريخ"}</th><th>${t("transfers.from")}</th><th>${t("transfers.to")}</th><th>${t("transfers.items")}</th><th>${t("transfers.status")}</th><th>${t("transfers.user")}</th>
              </tr></thead>
              <tbody>${rowsHtml || `<tr><td colspan="7">—</td></tr>`}</tbody>
            </table>
            </body></html>`);
      w.document.close(); w.focus(); setTimeout(() => { try { w.print(); } catch { /* ignore */ } }, 400); w.addEventListener("afterprint", () => setTimeout(() => f.remove(), 500)); setTimeout(() => f.remove(), 120000);
    } finally {
      setPrinting(false);
    }
  };

  return (
    <>
      <PageHeader title={t("transfers.title")}>
        {isManager && (
          <a
            className="btn"
            href="/transfers?status=pending"
            style={{ position: "relative", textDecoration: "none" }}
            title={t("transfers.pending")}
          >
            🔔
            {(pendingCount ?? 0) > 0 && (
              <span
                style={{
                  position: "absolute",
                  top: -6,
                  insetInlineEnd: -6,
                  background: "var(--danger, #dc2626)",
                  color: "#fff",
                  borderRadius: 999,
                  fontSize: 11,
                  padding: "1px 5px",
                  lineHeight: 1,
                }}
              >
                {pendingCount}
              </span>
            )}
          </a>
        )}
        <button className="btn btn-primary" onClick={() => setCreating(true)}>
          {t("transfers.new")}
        </button>
        <button className="btn-print pill-lg" disabled={printing} onClick={() => void printList()}>
          {printing ? t("… جارٍ التجهيز") : t("طباعة")}
        </button>
      </PageHeader>
      <Alert>{list.error || act.error}</Alert>
      <div className="toolbar page-actions transfers-toolbar" style={{ marginBottom: 14 }}>
        <select value={statusFilter} onChange={(e) => { setStatusFilter(e.target.value); setSearchParams(e.target.value ? { status: e.target.value } : {}); }} aria-label={t("transfers.status")}>
          <option value="">{t("transfers.allStatuses")}</option>
          <option value="pending">{t("transfers.pending")}</option>
          <option value="in_transit">{t("في الطريق")}</option>
          <option value="completed">{t("مكتمل")}</option>
          <option value="approved">{t("transfers.approved")}</option>
          <option value="rejected">{t("transfers.rejected")}</option>
          <option value="cancelled">{t("ملغي")}</option>
        </select>
        <select value={fromWh} onChange={(e) => setFromWh(e.target.value)} aria-label={t("transfers.from") + " " + t("common.warehouse")}>
          <option value="">{t("transfers.from")} {t("common.warehouse")}</option>
          {whList.filter((w) => !w.is_transit).map((w) => (
            <option key={w.id} value={w.id}>{w.name}</option>
          ))}
        </select>
        <select value={toWh} onChange={(e) => setToWh(e.target.value)} aria-label={t("إلى مخزن")}>
          <option value="">{t("إلى مخزن")}</option>
          {whList.filter((w) => !w.is_transit).map((w) => (
            <option key={w.id} value={w.id}>{w.name}</option>
          ))}
        </select>
        <span className="tr-filter-label">📅 {t("من تاريخ")}</span>
        <input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} aria-label={t("من تاريخ")} title={t("من تاريخ")} />
        <span className="tr-filter-label">📅 {t("إلى تاريخ")}</span>
        <input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} aria-label={t("إلى تاريخ")} title={t("إلى تاريخ")} />
      </div>
      <div className="card table-wrap">
        {list.loading && !list.data ? (
          <Loading />
        ) : list.data && list.data.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>number</th>
                <th>{t("common.date") ?? "التاريخ"}</th>
                <th>{t("transfers.from")}</th>
                <th>{t("transfers.to")}</th>
                <th className="num">{t("transfers.items")}</th>
                <th>{t("transfers.status")}</th>
                <th>{t("transfers.user")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {list.data.map((trf) => (
                <tr key={trf.id}>
                  <td>TR-{trf.id}</td>
                  <td>{dateTime(trf.created_at)}</td>
                  <td>{trf.from_warehouse_name}</td>
                  <td>{trf.to_warehouse_name}</td>
                  <td className="num">{num(trf.items.length)}</td>
                  <td>{statusBadge(trf.status)}</td>
                  <td dir="ltr">{trf.username ?? "—"}</td>
                  <td className="actions">
                    <button className="btn btn-sm" onClick={() => setView(trf)}>
                      review
                    </button>
                    <button
                      className="btn-edit"
                      disabled={!(isManager && canEditTransfer(trf)) || act.busy}
                      title={isManager && canEditTransfer(trf) ? undefined : t("تعديل التحويل متاح للمدير فقط")}
                      onClick={() => setEditing(trf)}
                    >
                      {t("تعديل")}
                    </button>
                    {isManager && trf.status === "in_transit" && (
                      <button className="btn btn-sm btn-primary" disabled={act.busy} onClick={() => setReceiving(trf)}>
                        📦 {t("استلام")}
                      </button>
                    )}
                    {isManager && trf.status === "in_transit" && (
                      <button className="btn btn-sm btn-danger" disabled={act.busy} onClick={() => cancelTransit(trf)}>
                        {t("إلغاء")}
                      </button>
                    )}
                    {((trf.status === "pending" && (isManager || trf.username === user?.username)) || (trf.status !== "pending" && isManager && !trf.traces?.length)) && (
                      <button className="btn btn-sm btn-danger" disabled={act.busy} onClick={() => remove(trf)}>
                        delete
                      </button>
                    )}
                    {isManager && trf.status === "pending" && (
                      <>
                        <button className="btn btn-sm btn-primary" disabled={act.busy} onClick={() => approve(trf)}>
                          {t("اعتماد")}
                        </button>
                        <button className="btn btn-sm btn-danger" disabled={act.busy} onClick={() => reject(trf)}>
                          {t("رفض")}
                        </button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{t("transfers.empty")}</Empty>
        )}
        <Pager list={list} />
      </div>
      {creating && (
        <NewTransfer
          onClose={() => setCreating(false)}
          onDone={(t) => {
            setCreating(false);
            list.reload();
            setView(t);
          }}
        />
      )}
      {view && <ViewTransfer t={view} onClose={() => setView(null)} onApprove={isManager ? approve : undefined} onReject={isManager ? reject : undefined} onEdit={isManager && canEditTransfer(view) ? (t) => { setView(null); setEditing(t); } : undefined} onDelete={isManager && view.status === "completed" ? (t) => { remove(t); setView(null); } : undefined} onReceive={isManager ? (t) => { setView(null); setReceiving(t); } : undefined} onCancelTransit={isManager ? cancelTransit : undefined} />}
      {editing && <EditTransfer t={editing} onClose={() => setEditing(null)} onDone={() => { setEditing(null); list.reload(); }} />}
      {receiving && <ReceiveTransfer t={receiving} onClose={() => setReceiving(null)} onDone={() => { setReceiving(null); list.reload(); }} />}
    </>
  );
}

function ReceiveTransfer({ t: trf, onClose, onDone }: { t: StockTransfer; onClose: () => void; onDone: () => void }) {
  const { t } = useI18n();
  const { busy, error, run } = useAction();
  const [accepted, setAccepted] = useState<Record<number, string>>(() =>
    Object.fromEntries(trf.items.map((i) => [i.product_id, String(Number((i.quantity - (i.received_quantity ?? 0) - (i.rejected_quantity ?? 0)).toFixed(3)))])),
  );
  const [rejected, setRejected] = useState<Record<number, string>>(() =>
    Object.fromEntries(trf.items.map((i) => [i.product_id, "0"])),
  );
  const lines = trf.items
    .map((i) => ({ i, accepted: Number(accepted[i.product_id] ?? "0"), rejected: Number(rejected[i.product_id] ?? "0") }))
    .filter((l) => l.accepted > 0 || l.rejected > 0)
    .map((l) => ({ product_id: l.i.product_id, quantity: l.accepted, rejected_quantity: l.rejected }));
  const over = trf.items.some((i) =>
    Number((Number(accepted[i.product_id] ?? "0") + Number(rejected[i.product_id] ?? "0")).toFixed(3)) >
      Number((i.quantity - (i.received_quantity ?? 0) - (i.rejected_quantity ?? 0)).toFixed(3)),
  );

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (lines.length === 0 || over) return;
    void run(async () => {
      await api.post(`/stock-transfers/${trf.id}/receive`, { items: lines });
      onDone();
    });
  };

  return (
    <Modal title={`${t("استلام التحويل")} TR-${trf.id}`} onClose={onClose}>
      <form onSubmit={submit}>
        <Alert>{error}</Alert>
        {!!trf.traces?.length && <p>تُحسم اللوطات والأرقام بالترتيب الظاهر، المقبول أولاً ثم المرفوض. طابقها مع الشحنة قبل التأكيد.</p>}
        <p className="muted" style={{ marginTop: 0 }}>
          {t("يُنقل المقبول إلى ")}<b>{trf.to_warehouse_name}</b>{t("، ويعاد المرفوض إلى ")}<b>{trf.from_warehouse_name}</b>{t(". اترك غير المحسوم صفرًا ليبقى في الطريق.")}
        </p>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("الصنف")}</th>
                <th className="num">{t("في الطريق")}</th>
                <th className="num">{t("المقبول")}</th>
                <th className="num">{t("المرفوض")}</th>
              </tr>
            </thead>
            <tbody>
              {trf.items.map((i) => {
                const remaining = Number((i.quantity - (i.received_quantity ?? 0) - (i.rejected_quantity ?? 0)).toFixed(3));
                return (
                  <tr key={i.product_id}>
                    <td>{i.product_name} <span className="muted" dir="ltr">{i.sku}</span><Tracking transfer={trf} pid={i.product_id} /></td>
                    <td className="num">{num(remaining)}</td>
                    <td className="num">
                      <input
                        type="number"
                        min="0"
                        step="0.001"
                        style={{ width: 100 }}
                        value={accepted[i.product_id] ?? ""}
                        aria-label={`${t("الكمية المقبولة ")}${i.product_name ?? i.product_id}`}
                        onChange={(e) => setAccepted((q) => ({ ...q, [i.product_id]: e.target.value }))}
                      />
                    </td>
                    <td className="num">
                      <input
                        type="number"
                        min="0"
                        step="0.001"
                        style={{ width: 100 }}
                        value={rejected[i.product_id] ?? "0"}
                        aria-label={`${t("الكمية المرفوضة ")}${i.product_name ?? i.product_id}`}
                        onChange={(e) => setRejected((q) => ({ ...q, [i.product_id]: e.target.value }))}
                      />
                      {Number((Number(accepted[i.product_id] ?? "0") + Number(rejected[i.product_id] ?? "0")).toFixed(3)) > remaining && (
                        <div className="muted" style={{ color: "var(--danger)" }}>
                          {t("المتبقي ")}{num(remaining)}{t(" فقط")}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div className="actions">
          <button type="submit" className="btn btn-primary" disabled={busy || lines.length === 0 || over}>
            {busy ? t("جارٍ الاستلام…") : t("تأكيد الاستلام")}
          </button>
          <button type="button" className="btn" onClick={onClose}>
            {t("إلغاء")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
