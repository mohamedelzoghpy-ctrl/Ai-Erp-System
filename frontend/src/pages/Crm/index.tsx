/** العملاء المحتملون (CRM) — غلاف الشاشة: الخط المرئي والجدول والتحليلات والنوافذ (بعد تقسيم الملف الأصلي). */
import { useState, type FormEvent } from "react";
import { api } from "../../api";
import { useFetch, usePagedList } from "../../hooks";
import { useI18n } from "../../i18n";
import { dateTime, money } from "../../format";
import { Alert, Empty, Loading, Modal, PageHeader, Pager } from "../../ui";
import { useAuth } from "../../auth";
import { useImportProgress } from "../../importProgress";
import { SOURCE_LABELS, STAGES, STAGE_LABELS, StageBadge, dtLocal } from "./shared";
import type { CrmFunnelOut, CrmRepPerfRow, CrmSourceRow, CrmStaleRow, CrmTaskOut, ImportPreview, ImportResult, Lead, LeadForm, QuoteRow } from "./shared";
import { LeadKanban } from "./LeadKanban";
import { ActivitiesModal } from "./ActivitiesModal";
import { CrmAnalytics } from "./CrmAnalytics";
import { CrmTasksPanel } from "./TasksPanel";
import { LeadImportModal } from "./LeadImportModal";
import { QuoteModal } from "./QuoteModal";
import { LeadFormModal } from "./LeadFormModal";

/** العملاء المحتملون (CRM): مراحل البيع + أنشطة المتابعة + التحويل لعميل فعلي. */
export default function Crm() {
  const { t } = useI18n();
  const { can } = useAuth();
  const canUpdate = can("crm.lead.update");
  const reps = useFetch(() => api.get<{ id: number; name: string; code: string }[]>("/reps"), "crm-reps");
  const [stage, setStage] = useState<string>("");
  const [search, setSearch] = useState("");
  const [view, setView] = useState<"table" | "kanban" | "analytics" | "tasks">("kanban");
  const [followUp, setFollowUp] = useState<"" | "today" | "overdue">("");
  const leads = usePagedList<Lead>("/crm/leads", { status: stage || undefined, search: search || undefined, follow_up: followUp || undefined });
  const board = useFetch(() => api.get<Lead[]>("/crm/leads?limit=200"), "crm-board");

  const [openAdd, setOpenAdd] = useState(false);
  const [editing, setEditing] = useState<Lead | null>(null);
  const [actLead, setActLead] = useState<Lead | null>(null);
  const [confirmConv, setConfirmConv] = useState<Lead | null>(null);
  const [confirmDel, setConfirmDel] = useState<Lead | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [dupMatches, setDupMatches] = useState<{ kind: string; id: number; name: string; code: string }[] | null>(null);
  const [quoteLead, setQuoteLead] = useState<Lead | null>(null);
  const [quoteRows, setQuoteRows] = useState<QuoteRow[]>([{ product_id: "", quantity: "1", unit_price: "" }]);
  const [quoteBusy, setQuoteBusy] = useState(false);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [bulkAction, setBulkAction] = useState<"" | "assign_rep" | "set_stage" | "set_follow_up">("");
  const [bulkValue, setBulkValue] = useState<string>("");
  const [bulkReason, setBulkReason] = useState("");
  const [importOpen, setImportOpen] = useState(false);
  const [importPreview, setImportPreview] = useState<ImportPreview | null>(null);
  const [importBusy, setImportBusy] = useState(false);
  const [importResult, setImportResult] = useState<ImportResult | null>(null);
  const importProg = useImportProgress();
  const tasks = useFetch(() => api.get<CrmTaskOut[]>("/crm/tasks?status=open"), "crm-tasks");
  const products = useFetch(() => api.get<{ id: number; name: string; sale_price: string }[]>("/products?limit=500"), "crm-products");
  const warehouseList = useFetch(() => api.get<{ id: number; name: string }[]>("/warehouses"), "crm-warehouses");
  const funnel = useFetch(() => api.get<CrmFunnelOut>("/crm/reports/funnel"), "crm-funnel");
  const sources = useFetch(() => api.get<CrmSourceRow[]>("/crm/reports/sources"), "crm-sources");
  const repPerf = useFetch(() => api.get<CrmRepPerfRow[]>("/crm/reports/reps-performance"), "crm-rep-perf");
  const stale = useFetch(() => api.get<CrmStaleRow[]>("/crm/reports/stale?days=14"), "crm-stale");

  const emptyForm: LeadForm = { name: "", company_name: "", phone: "", email: "", address: "", source: "walk_in", status: "new", expected_value: "", assigned_rep_id: "", next_follow_up_at: "", lost_reason: "", notes: "" };
  const [f, setF] = useState(emptyForm);

  const repName = (id: number | null) => {
    if (!id) return "—";
    const r = (reps.data ?? []).find((x) => x.id === id);
    return r ? r.name : `#${id}`;
  };

  const submitAdd = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const created = await api.post<Lead>("/crm/leads", {
        name: f.name.trim(),
        company_name: f.company_name.trim() || null,
        phone: f.phone.trim() || null,
        email: f.email.trim() || null,
        address: f.address.trim() || null,
        source: f.source,
        expected_value: f.expected_value.trim() === "" ? "0" : f.expected_value,
        assigned_rep_id: f.assigned_rep_id === "" ? null : Number(f.assigned_rep_id),
        next_follow_up_at: f.next_follow_up_at ? new Date(f.next_follow_up_at).toISOString() : null,
        notes: f.notes.trim() || null,
      });
      setOpenAdd(false);
      setDupMatches(null);
      board.reload();
      setF(emptyForm);
      setNote(`${t("تم إضافة العميل المحتمل «")}${created.name}${t("» بكود ")}${created.code}${t(".")}`);
      leads.reload();
    } catch (err) {
      const msg = (err as Error).message;
      if (msg.includes("duplicates") || msg.includes("بنفس رقم الهاتف")) {
        // استخرج المطابقات من تفاصيل الخطأ واعرض تأكيد المتابعة
        try {
          const parsed = JSON.parse(msg);
          if (parsed?.duplicates) { setDupMatches(parsed.duplicates); setError(null); setBusy(false); return; }
        } catch { /* التفاصيل ليست JSON — اعرض الرسالة كما هي */ }
        setDupMatches([]);
        setError(null);
        setBusy(false);
        return;
      }
      setError(msg);
    } finally {
      setBusy(false);
    }
  };

  const forceCreate = () => {
    setDupMatches(null);
    void (async () => {
      setBusy(true);
      setError(null);
      try {
        await api.post<Lead>("/crm/leads?force=true", {
          name: f.name.trim(),
          company_name: f.company_name.trim() || null,
          phone: f.phone.trim() || null,
          email: f.email.trim() || null,
          address: f.address.trim() || null,
          source: f.source,
          expected_value: f.expected_value.trim() === "" ? "0" : f.expected_value,
          assigned_rep_id: f.assigned_rep_id === "" ? null : Number(f.assigned_rep_id),
          next_follow_up_at: f.next_follow_up_at ? new Date(f.next_follow_up_at).toISOString() : null,
          notes: f.notes.trim() || null,
        });
        setOpenAdd(false);
        board.reload();
        leads.reload();
        setNote(`${t("أُنشئ القائد رغم التكرار المحتمل.")}`);
        setF(emptyForm);
      } catch (err) {
        setError((err as Error).message);
      } finally {
        setBusy(false);
      }
    })();
  };

  const submitQuotation = async (e: FormEvent) => {
    e.preventDefault();
    if (!quoteLead) return;
    const items = quoteRows.filter((r) => r.product_id !== "" && Number(r.quantity) > 0 && Number(r.unit_price) >= 0)
      .map((r) => ({ product_id: Number(r.product_id), quantity: Number(r.quantity), unit_price: r.unit_price }));
    if (items.length === 0) return;
    setQuoteBusy(true);
    setError(null);
    try {
      const res = await api.post<{ quotation: { code: string } }>(`/crm/leads/${quoteLead.id}/quotation`, {
        warehouse_id: (warehouseList.data ?? [])[0]?.id ?? 0,
        items,
      });
      setQuoteLead(null);
      setQuoteRows([{ product_id: "", quantity: "1", unit_price: "" }]);
      setNote(`${t("أُنشئ عرض سعر")} ${res.quotation.code} ${t("— ستجده في أوامر البيع (عروض الأسعار).")}`);
      board.reload();
      leads.reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setQuoteBusy(false);
    }
  };

  const openEdit = (l: Lead) => {
    setEditing(l);
    setF({
      name: l.name, company_name: l.company_name ?? "", phone: l.phone ?? "", email: l.email ?? "",
      address: l.address ?? "", source: l.source, status: l.status, expected_value: String(l.expected_value ?? "0"),
      assigned_rep_id: l.assigned_rep_id ? String(l.assigned_rep_id) : "",
      next_follow_up_at: dtLocal(l.next_follow_up_at), lost_reason: l.lost_reason ?? "", notes: l.notes ?? "",
    });
    setError(null);
  };

  const submitEdit = async (e: FormEvent) => {
    e.preventDefault();
    if (!editing) return;
    setError(null);
    setBusy(true);
    try {
      await api.patch(`/crm/leads/${editing.id}`, {
        name: f.name.trim(),
        company_name: f.company_name.trim() || null,
        phone: f.phone.trim() || null,
        email: f.email.trim() || null,
        address: f.address.trim() || null,
        source: f.source,
        status: f.status,
        expected_value: f.expected_value.trim() === "" ? "0" : f.expected_value,
        assigned_rep_id: f.assigned_rep_id === "" ? null : Number(f.assigned_rep_id),
        next_follow_up_at: f.next_follow_up_at ? new Date(f.next_follow_up_at).toISOString() : null,
        lost_reason: f.lost_reason.trim() || null,
        notes: f.notes.trim() || null,
      });
      setEditing(null);
      board.reload();
      setNote(`${t("تم تحديث «")}${editing.name}${t("».")}`);
      leads.reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const doConvert = async (l: Lead) => {
    setBusy(true);
    setError(null);
    try {
      const res = await api.post<Lead>(`/crm/leads/${l.id}/convert`);
      setConfirmConv(null);
      setNote(`${t("تحوّل «")}${res.name}${t("» إلى عميل فعلي — ستجده في صفحة العملاء.")}`);
      leads.reload();
    } catch (err) {
      setConfirmConv(null);
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const doDelete = async (l: Lead) => {
    setBusy(true);
    setError(null);
    try {
      await api.del(`/crm/leads/${l.id}`);
      setConfirmDel(null);
      setNote(`${t("تم حذف العميل المحتمل «")}${l.name}${t("».")}`);
      leads.reload();
    } catch (err) {
      setConfirmDel(null);
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader title={t("العملاء المحتملون (CRM)")}>
        <button className="btn btn-primary" onClick={() => { setError(null); setF(emptyForm); setOpenAdd(true); }}>
          {"+ "}{t("إضافة عميل محتمل")}
        </button>
      </PageHeader>

      <div className="crm-toolbar">
        <div className="crm-toolbar-top">
          <label className="crm-search">
            <span aria-hidden="true">⌕</span>
            <input
              type="search"
              placeholder={t("ابحث بالاسم أو الشركة أو الهاتف…")}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </label>
          <select
            className="crm-followup-filter"
            value={followUp}
            onChange={(e) => setFollowUp(e.target.value as "" | "today" | "overdue")}
          >
            <option value="">{t("كل المواعيد")}</option>
            <option value="today">{t("متابعات اليوم")}</option>
            <option value="overdue">{t("متابعات متأخرة")}</option>
          </select>
        </div>

        <div className="crm-view-tabs" role="tablist" aria-label={t("عرض العملاء المحتملين")}>
          <button type="button" role="tab" aria-selected={view === "kanban"} className={view === "kanban" ? "active" : ""} onClick={() => setView("kanban")}>📋 {t("خط البيع")}</button>
          <button type="button" role="tab" aria-selected={view === "table"} className={view === "table" ? "active" : ""} onClick={() => setView("table")}>📄 {t("جدول")}</button>
          <button type="button" role="tab" aria-selected={view === "analytics"} className={view === "analytics" ? "active" : ""} onClick={() => setView("analytics")}>📊 {t("تحليلات")}</button>
          <button type="button" role="tab" aria-selected={view === "tasks"} className={view === "tasks" ? "active" : ""} onClick={() => setView("tasks")}>✅ {t("المهام")}{(tasks.data ?? []).length > 0 ? ` (${(tasks.data ?? []).length})` : ""}</button>
          <button type="button" className="crm-import-btn" onClick={() => { setImportOpen(true); setImportPreview(null); setImportResult(null); }}>📥 {t("استيراد Excel")}</button>
        </div>

        <div className="crm-stage-filters" aria-label={t("تصفية حسب المرحلة")}>
          <button type="button" className={stage === "" ? "active" : ""} onClick={() => setStage("")}>{t("الكل")}</button>
          {STAGES.map((s) => (
            <button
              key={s.key}
              type="button"
              className={stage === s.key ? "active" : ""}
              style={stage === s.key ? { background: s.bg, color: s.color, borderColor: s.color } : undefined}
              onClick={() => setStage(s.key)}
            >
              {(STAGE_LABELS as any)[s.key]}
            </button>
          ))}
        </div>
      </div>

      <Alert>{leads.error}</Alert>
      {error && <Alert>{error}</Alert>}
      {note && (
        <div dir="rtl" style={{ marginBottom: 10, padding: "8px 12px", borderRadius: 8, fontSize: 13, background: "var(--ok-bg)", color: "var(--ok)" }}>
          {note}
        </div>
      )}

      {selected.size > 0 && view === "table" && (
        <div className="card card-pad" style={{ marginBottom: 10, display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end" }}>
          <b>{t("المحدد")}: {selected.size}</b>
          <select value={bulkAction} onChange={(e) => { setBulkAction(e.target.value as any); setBulkValue(""); }}>
            <option value="">{t("اختر إجراء…")}</option>
            <option value="assign_rep">{t("إسناد لمندوب")}</option>
            <option value="set_stage">{t("تغيير مرحلة")}</option>
            <option value="set_follow_up">{t("تحديد متابعة")}</option>
          </select>
          {bulkAction === "assign_rep" && (
            <select value={bulkValue} onChange={(e) => setBulkValue(e.target.value)}>
              <option value="">{t("اختر مندوبًا…")}</option>
              {(reps.data ?? []).map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
            </select>
          )}
          {bulkAction === "set_stage" && (
            <>
              <select value={bulkValue} onChange={(e) => setBulkValue(e.target.value)}>
                <option value="">{t("اختر مرحلة…")}</option>
                {STAGES.map((s) => <option key={s.key} value={s.key}>{(STAGE_LABELS as any)[s.key]}</option>)}
              </select>
              {bulkValue === "lost" && <input placeholder={t("سبب الفقد")} value={bulkReason} onChange={(e) => setBulkReason(e.target.value)} />}
            </>
          )}
          {bulkAction === "set_follow_up" && (
            <input type="datetime-local" dir="ltr" value={bulkValue} onChange={(e) => setBulkValue(e.target.value)} />
          )}
          <button
            className="btn btn-primary btn-sm"
            disabled={!bulkAction || (bulkAction !== "set_follow_up" && !bulkValue) || (bulkAction === "set_follow_up" && !bulkValue)}
            onClick={() => {
              void (async () => {
                try {
                  const res = await api.post<{ updated: number; skipped: any[] }>("/crm/leads/bulk", {
                    ids: [...selected],
                    action: bulkAction,
                    assigned_rep_id: bulkAction === "assign_rep" ? Number(bulkValue) : undefined,
                    status: bulkAction === "set_stage" ? bulkValue : undefined,
                    lost_reason: bulkAction === "set_stage" ? bulkReason.trim() || undefined : undefined,
                    next_follow_up_at: bulkAction === "set_follow_up" && bulkValue ? new Date(bulkValue).toISOString() : undefined,
                  });
                  setNote(`${t("حدّث")} ${res.updated} ${t("قائد")}${res.skipped.length ? ` — ${t("تجاهل")} ${res.skipped.length}` : ""}`);
                  setSelected(new Set());
                  setBulkAction("");
                  setBulkValue("");
                  leads.reload();
                  board.reload();
                } catch (err) {
                  setError((err as Error).message);
                }
              })();
            }}
          >
            {t("تنفيذ")}
          </button>
          <button className="btn btn-sm" onClick={() => setSelected(new Set())}>{t("إلغاء التحديد")}</button>
        </div>
      )}

      {view === "kanban" ? (
        <LeadKanban
          leads={board.data ?? []}
          loading={board.loading && !board.data}
          canUpdate={canUpdate}
          onMove={(leadId, newStatus) => {
            const lead = (board.data ?? []).find((x) => x.id === leadId);
            if (!lead || lead.status === newStatus) return;
            const apply = (extra?: Record<string, unknown>) => {
              void (async () => {
                try {
                  await api.patch(`/crm/leads/${leadId}`, { status: newStatus, ...extra });
                  board.reload();
                  leads.reload();
                } catch (err) {
                  setError((err as Error).message);
                }
              })();
            };
            if (newStatus === "lost") {
              const reason = window.prompt(t("سبب الفقد (مطلوب):"), "");
              if (!reason || !reason.trim()) return;
              apply({ lost_reason: reason.trim() });
            } else {
              apply();
            }
          }}
          onOpenActs={(l) => setActLead(l)}
          onEdit={(l) => openEdit(l)}
          onQuote={(l) => { setQuoteLead(l); setQuoteRows([{ product_id: "", quantity: "1", unit_price: "" }]); }}
        />
      ) : (
      <div className="card table-wrap">
        {leads.loading && !leads.data ? (
          <Loading />
        ) : leads.data && leads.data.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th><input type="checkbox" checked={leads.data?.length ? selected.size === leads.data.length : false} onChange={(e) => setSelected(e.target.checked ? new Set(leads.data?.map((l) => l.id) ?? []) : new Set())} /></th>
                <th>{t("الكود")}</th>
                <th>{t("الاسم")}</th>
                <th>{t("الشركة / النشاط")}</th>
                <th>{t("الهاتف")}</th>
                <th>{t("المصدر")}</th>
                <th>{t("المرحلة")}</th>
                <th className="num">{t("القيمة المتوقعة")}</th>
                <th>{t("المندوب المسؤول")}</th>
                <th>{t("أُنشئ في")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {leads.data.map((l) => (
                <tr key={l.id} style={l.converted_customer_id ? { opacity: 0.7 } : undefined}>
                  <td><input type="checkbox" checked={selected.has(l.id)} onChange={(e) => {
                    const ns = new Set(selected);
                    if (e.target.checked) ns.add(l.id); else ns.delete(l.id);
                    setSelected(ns);
                  }} /></td>
                  <td className="num-center" dir="ltr">{l.code}</td>
                  <td>{l.name}</td>
                  <td>{l.company_name ?? "—"}</td>
                  <td dir="ltr">
                    {l.phone ?? "—"}
                    {l.phone && l.phone.replace(/[^0-9]/g, "").length >= 8 && (
                      <>
                        {" "}
                        <a href={`https://wa.me/${(l.phone.startsWith("0") ? "2" : "") + l.phone.replace(/[^0-9]/g, "")}`} target="_blank" rel="noreferrer" title="WhatsApp">💬</a>
                      </>
                    )}
                  </td>
                  <td>{t(SOURCE_LABELS[l.source] ?? l.source)}</td>
                  <td><StageBadge status={l.status} /></td>
                  <td className="num">{money(l.expected_value)}</td>
                  <td>{repName(l.assigned_rep_id)}</td>
                  <td>{dateTime(l.created_at)}</td>
                  <td className="actions crm-row-actions">
                    <button className="btn-edit" onClick={() => openEdit(l)}>{t("تعديل")}</button>
                    <button className="crm-action-follow" onClick={() => setActLead(l)}>
                      📞 {t("متابعة")}
                    </button>
                    {!l.converted_customer_id && l.status !== "won" && (
                      <button className="crm-action-convert" onClick={() => setConfirmConv(l)}>
                        ✅ {t("تحويل لعميل")}
                      </button>
                    )}
                    <button
                      className="btn-delete"
                      onClick={() => setConfirmDel(l)}
                    >
                      {t("حذف")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>{search || stage ? t("لا توجد نتائج مطابقة.") : t("لا يوجد عملاء محتملون — اضغط «إضافة عميل محتمل» للبدء.")}</Empty>
        )}
      </div>
      )}

      {view === "analytics" && funnel.data && (
        <CrmAnalytics
          funnel={funnel}
          sources={sources}
          repPerf={repPerf}
          stale={stale}
          boardLeads={board.data ?? []}
          onOpenActs={(l) => setActLead(l)}
        />
      )}
      <Pager list={leads} style={view !== "table" ? { display: "none" } : undefined} />

      {view === "tasks" && <CrmTasksPanel tasks={tasks} onError={(msg) => setError(msg)} />}

      {importOpen && (
        <LeadImportModal
          error={error}
          importBusy={importBusy}
          importPreview={importPreview}
          importResult={importResult}
          importProg={importProg}
          onClose={() => setImportOpen(false)}
          setImportPreview={setImportPreview}
          setImportResult={setImportResult}
          setImportBusy={setImportBusy}
          onError={(msg) => setError(msg)}
          onDone={() => { leads.reload(); board.reload(); }}
        />
      )}

      {dupMatches !== null && (
        <Modal title={t("⚠️ رقم هاتف موجود مسبقًا")} onClose={() => setDupMatches(null)}>
          <p style={{ margin: "0 0 8px" }}>{t("يوجد سجلات بنفس رقم الهاتف:")}</p>
          <div className="table-wrap" style={{ marginBottom: 10 }}>
            <table>
              <thead><tr><th>{t("النوع")}</th><th>{t("الاسم")}</th><th dir="ltr">{t("الكود")}</th></tr></thead>
              <tbody>
                {dupMatches.map((m, i) => (
                  <tr key={i}>
                    <td>{m.kind === "customer" ? t("عميل فعلي") : t("قائد")}</td>
                    <td>{m.name}</td>
                    <td dir="ltr">{m.code}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="form-actions">
            <button className="btn btn-primary" onClick={forceCreate}>{t("متابعة بالرغم من ذلك")}</button>
            <button className="btn" onClick={() => setDupMatches(null)}>{t("إلغاء")}</button>
          </div>
        </Modal>
      )}

      {quoteLead && (
        <QuoteModal
          quoteLead={quoteLead}
          quoteRows={quoteRows}
          setQuoteRows={setQuoteRows}
          quoteBusy={quoteBusy}
          error={error}
          products={products}
          warehouseList={warehouseList}
          onSubmit={submitQuotation}
          onClose={() => setQuoteLead(null)}
        />
      )}

      {(openAdd || editing) && (
        <LeadFormModal
          editing={editing}
          f={f}
          setF={setF}
          busy={busy}
          error={error}
          reps={reps}
          onSubmit={editing ? submitEdit : submitAdd}
          onClose={() => { setOpenAdd(false); setEditing(null); }}
        />
      )}

      {actLead && <ActivitiesModal lead={actLead} onClose={() => setActLead(null)} />}

      {confirmConv && (
        <Modal title={`${t("تحويل لعميل فعلي — ")}${confirmConv.name}`} onClose={() => setConfirmConv(null)}>
          <p style={{ margin: "0 0 6px" }}>
            {t("سيُنشأ سجل عميل جديد في صفحة العملاء باسم ")}
            <strong>{confirmConv.company_name || confirmConv.name}</strong>
            {t(" وستُعلَّم المرحلة «تحوّل لعميل». متابعة؟")}
          </p>
          <div className="form-actions" style={{ marginTop: 14 }}>
            <button className="btn btn-primary" disabled={busy} onClick={() => void doConvert(confirmConv)}>
              {busy ? t("جارٍ التحويل…") : t("نعم، تحويل")}
            </button>
            <button type="button" className="btn" onClick={() => setConfirmConv(null)}>{t("إلغاء")}</button>
          </div>
        </Modal>
      )}

      {confirmDel && (
        <Modal title={`${t("حذف العميل المحتمل — ")}${confirmDel.name}`} onClose={() => setConfirmDel(null)}>
          <p style={{ margin: "0 0 6px" }}>
            {t("هل أنت متأكد من حذف ")}<strong>{confirmDel.name}</strong>{t(" (")}{confirmDel.code}{t(")؟ سيُحذف مع كل أنشطة المتابعة. لا يمكن الرجوع بعد الحذف.")}
          </p>
          <div className="form-actions" style={{ marginTop: 14 }}>
            <button className="btn-delete" disabled={busy} onClick={() => void doDelete(confirmDel)}>
              {busy ? t("جارٍ الحذف…") : t("نعم، حذف")}
            </button>
            <button type="button" className="btn" onClick={() => setConfirmDel(null)}>{t("إلغاء")}</button>
          </div>
        </Modal>
      )}
    </>
  );
}
