/** أرضية التشغيل الرقمية — شاشة لمس لكل خط: بدء وإنتاج وهالك وإنهاء الأوامر (مقسّم من ProductionOrders.tsx). */
import { useState } from "react";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { useAction, useFetch } from "../../hooks";
import { num } from "../../format";
import { PRODUCTION_STATUS_LABEL } from "../../types";
import type { ProductionLine, ProductionOrder } from "../../types";
import { Alert, Empty, Field, Loading, Modal } from "../../ui";
import type { FormEvent } from "react";

/** أرضية التشغيل الرقمية — شاشة لمس لكل خط: بدء/إنتاج/هالك + مسح باركود الأوامر. */
export function ShopFloor() {
  const { t } = useI18n();
  const today = (() => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; })();
  const scheduledToday = useFetch(() => api.get<ProductionOrder[]>(`/production-orders?scheduled_from=${today}&scheduled_to=${today}&limit=300`), "floor-today");
  const running = useFetch(() => api.get<ProductionOrder[]>("/production-orders?status=in_progress&limit=300"), "floor-running");
  const lines = useFetch(() => api.get<ProductionLine[]>("/production-lines"), "floor-lines");
  const { busy, error, run } = useAction();
  const [scan, setScan] = useState("");
  const [highlight, setHighlight] = useState<number | null>(null);
  const [produceFor, setProduceFor] = useState<ProductionOrder | null>(null);
  const [produceQty, setProduceQty] = useState("");
  const [scrapFor, setScrapFor] = useState<ProductionOrder | null>(null);
  const [scrapQty, setScrapQty] = useState("");
  const [scrapNotes, setScrapNotes] = useState("");
  // تأكيد الإنهاء من أرضية التشغيل — كان يُرحّل الفروق بضغطة واحدة بلا تأكيد (تدقيق 2026-11-19)
  const [closingFor, setClosingFor] = useState<ProductionOrder | null>(null);

  const scanOrder = () => {
    const term = scan.trim().toLowerCase();
    if (!term) return;
    const all = [...(running.data ?? []), ...(scheduledToday.data ?? [])];
    const found = all.find((o) => o.code.toLowerCase() === term) ?? all.find((o) => o.code.toLowerCase().includes(term));
    if (!found) { setHighlight(null); return; }
    setHighlight(found.id);
    setScan("");
    window.setTimeout(() => {
      document.getElementById(`floor-${found.id}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
      window.setTimeout(() => setHighlight(null), 4000);
    }, 60);
  };

  const remaining = (o: ProductionOrder) => Math.max(0, Number(o.qty_planned) - Number(o.qty_produced) - Number(o.qty_scrapped));

  const startOrder = (o: ProductionOrder) => run(async () => {
    await api.post(`/production-orders/${o.id}/issue`);
    scheduledToday.reload();
    running.reload();
  });
  const doProduce = (e: FormEvent) => {
    e.preventDefault();
    if (!produceFor) return;
    void run(async () => {
      await api.post(`/production-orders/${produceFor.id}/produce`, { qty: Number(produceQty) });
      setProduceFor(null);
      setProduceQty("");
      scheduledToday.reload();
      running.reload();
    });
  };
  const doScrap = (e: FormEvent) => {
    e.preventDefault();
    if (!scrapFor) return;
    void run(async () => {
      await api.post(`/production-orders/${scrapFor.id}/scrape`, { qty: Number(scrapQty), notes: scrapNotes || null });
      setScrapFor(null);
      setScrapQty("");
      setScrapNotes("");
      scheduledToday.reload();
      running.reload();
    });
  };

  const card = (o: ProductionOrder) => {
    const pct = Number(o.qty_planned) > 0 ? Math.round((Number(o.qty_produced) / Number(o.qty_planned)) * 100) : 0;
    return (
      <div key={o.id} id={`floor-${o.id}`} className={`floor-card${highlight === o.id ? " highlight" : ""}`}>
        <div className="floor-card-head">
          <b dir="ltr">{o.code}</b>
          <span>{o.product_name ?? `#${o.product_id}`}</span>
          <span className={`badge ${o.status === "in_progress" ? "badge-confirmed" : "badge-muted"}`}>{PRODUCTION_STATUS_LABEL[o.status]}</span>
        </div>
        <div className="floor-progress">
          <div className="floor-progress-bar"><span style={{ width: `${pct}%` }} /></div>
          <small>{t("المنتج ")}{num(o.qty_produced)}{t(" من ")}{num(o.qty_planned)}{t(" · المتبقي ")}{num(remaining(o))}</small>
        </div>
        <div className="floor-actions">
          {o.status === "draft" && (
            <button type="button" className="floor-btn floor-start" disabled={busy} onClick={() => void startOrder(o)}>▶️ {t("بدء التشغيل")}</button>
          )}
          {o.status === "in_progress" && (
            <>
              <button type="button" className="floor-btn floor-produce" disabled={busy} onClick={() => { setProduceFor(o); setProduceQty(String(remaining(o))); }}>➕ {t("إنتاج")}</button>
              <button type="button" className="floor-btn floor-scrap" disabled={busy} onClick={() => { setScrapFor(o); setScrapQty(""); setScrapNotes(""); }}>⚠️ {t("هالك")}</button>
              <button type="button" className="floor-btn floor-close" disabled={busy} onClick={() => setClosingFor(o)}>✅ {t("إنهاء")}</button>
            </>
          )}
        </div>
      </div>
    );
  };

  const rows: { label: string; lineId: number | null }[] = [
    { label: t("بدون خط"), lineId: null },
    ...(lines.data ?? []).map((l) => ({ label: l.name, lineId: l.id })),
  ];
  const inProgress = running.data ?? [];
  const todays = (scheduledToday.data ?? []).filter((o) => o.status === "draft");

  return (
    <div className="floor">
      {error && <Alert kind="error">{error}</Alert>}
      <div className="floor-scan">
        <input
          dir="ltr"
          placeholder={t("📡 امسح باركود الأمر أو اكتب رقمه ثم Enter")}
          value={scan}
          onChange={(e) => setScan(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); scanOrder(); } }}
        />
      </div>
      {running.loading && !running.data ? <Loading /> : (
        rows.map((row) => {
          const rowRunning = inProgress.filter((o) => (o.production_line_id ?? null) === row.lineId);
          const rowToday = todays.filter((o) => (o.production_line_id ?? null) === row.lineId);
          if (!rowRunning.length && !rowToday.length) return null;
          return (
            <div key={row.label + String(row.lineId)} className="floor-line">
              <h3 className="floor-line-title">🏭 {row.label}</h3>
              {rowRunning.length > 0 && <div className="floor-grid">{rowRunning.map(card)}</div>}
              {rowToday.length > 0 && (
                <>
                  <small className="hint">{t("مجدولة اليوم — بانتظار البدء")}</small>
                  <div className="floor-grid">{rowToday.map(card)}</div>
                </>
              )}
            </div>
          );
        })
      )}
      {(running.data ?? []).length === 0 && (scheduledToday.data ?? []).filter((o) => o.status === "draft").length === 0 && (
        <Empty>{t("لا أوامر على الأرضية — جدول أوامر من تبويب «📅 الجدولة»")}</Empty>
      )}

      {produceFor && (
        <Modal title={`${t("تسجيل إنتاج")} ${produceFor.code}`} onClose={() => setProduceFor(null)}>
          <form onSubmit={doProduce}>
            {error && <Alert kind="error">{error}</Alert>}
            <Field label={t("الكمية المنتجة")} hint={produceFor.status === "draft"
              ? t("أمر Backflush من المسودة: الخامات تُصرف آليًا الآن على هذا الحجم، وكل دفعة تالية تُخفّف نصيبها التراكمي.")
              : `${t("المتبقي")}: ${num(remaining(produceFor))}`}>
              <input type="number" min="0" step="0.001" value={produceQty} onChange={(e) => setProduceQty(e.target.value)} autoFocus />
            </Field>
            <div className="form-actions">
              <button type="submit" className="btn btn-primary" disabled={busy}>{t("تسجيل الدفعة")}</button>
              <button type="button" className="btn" onClick={() => setProduceFor(null)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}
      {scrapFor && (
        <Modal title={`${t("تسجيل هالك")} ${scrapFor.code}`} onClose={() => setScrapFor(null)}>
          <form onSubmit={doScrap}>
            {error && <Alert kind="error">{error}</Alert>}
            <Field label={t("كمية الهالك")}>
              <input type="number" min="0" step="0.001" value={scrapQty} onChange={(e) => setScrapQty(e.target.value)} autoFocus />
            </Field>
            <Field label={t("السبب / ملاحظات")}>
              <input value={scrapNotes} onChange={(e) => setScrapNotes(e.target.value)} />
            </Field>
            <div className="form-actions">
              <button type="submit" className="btn-delete" disabled={busy}>{t("تسجيل الهالك")}</button>
              <button type="button" className="btn" onClick={() => setScrapFor(null)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}
      {closingFor && (
        <Modal title={`${t("إنهاء الأمر")} ${closingFor.code}`} onClose={() => setClosingFor(null)}>
          <p style={{ marginTop: 0, fontSize: 13.5 }}>
            {t("هل أنت متأكد من إنهاء ")}<b dir="ltr">{closingFor.code}</b>
            {t("؟ الفروق المتبقية في WIP سترحّل لمصاريف متنوعة ولا يمكن الرجوع.")}
          </p>
          <div className="form-actions">
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void run(async () => {
              await api.post(`/production-orders/${closingFor.id}/close`);
              setClosingFor(null);
              scheduledToday.reload();
              running.reload();
            })}>{busy ? t("…") : t("✔ تأكيد الإنهاء")}</button>
            <button type="button" className="btn" onClick={() => setClosingFor(null)}>{t("إلغاء")}</button>
          </div>
        </Modal>
      )}
    </div>
  );
}
