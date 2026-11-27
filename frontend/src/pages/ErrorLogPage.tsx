/** سجل الأخطاء الدائم (admin.errors.view): قائمة بالفلاتر + الأسباب المتكررة (ملخص
 *  بالبصمة) + تفاصيل كاملة بالأثر (traceback) + مسح. نفس أنماط صفحة سجل التدقيق. */
import { useState } from "react";
import { api } from "../api";
import { dateTime } from "../format";
import { useI18n } from "../i18n";
import { useAction, useFetch, usePagedList } from "../hooks";
import type { ErrorLogEntry, ErrorLogSummaryRow } from "../types";
import { Alert, Empty, Loading, Modal, PageHeader, Pager } from "../ui";

const SOURCES = ["backend", "frontend", "mobile"] as const;
const KINDS = ["http_4xx", "http_5xx", "validation", "client_js", "mobile_js"] as const;

const KIND_LABEL: Record<string, string> = {
  http_4xx: "خطأ طلب",
  http_5xx: "خطأ داخلي",
  validation: "تحقق",
  client_js: "خطأ واجهة",
  mobile_js: "خطأ تطبيق",
  remediation: "إصلاح ذاتي",
};

interface RemediationAction {
  key: string;
  label: string;
  description: string;
}

const SOURCE_LABEL: Record<string, string> = {
  backend: "الخلفية",
  frontend: "الواجهة",
  mobile: "التطبيق",
};

export default function ErrorLogPage() {
  const { t } = useI18n();
  const [view, setView] = useState<"list" | "summary">("list");
  const [level, setLevel] = useState("");
  const [source, setSource] = useState("");
  const [kind, setKind] = useState("");
  const [statusCode, setStatusCode] = useState("");
  const [pathSearch, setPathSearch] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [fingerprint, setFingerprint] = useState("");
  const [detailId, setDetailId] = useState<number | null>(null);
  const [detail, setDetail] = useState<ErrorLogEntry | null>(null);
  const [clearError, setClearError] = useState<string | null>(null);
  const [remediationResult, setRemediationResult] = useState<string | null>(null);
  const [remediationProgress, setRemediationProgress] = useState<{ current: number; total: number } | null>(null);
  const { busy: detailBusy, error: detailError, run: runDetail } = useAction();
  const { busy: clearing, error: clearActionError, run: runClear } = useAction();
  const { busy: remediating, error: remediationError, run: runRemediation } = useAction();

  const runAllRemediation = () => {
    setRemediationResult(null);
    runRemediation(async () => {
      const actions = await api.get<RemediationAction[]>("/error-logs/remediate/catalog");
      setRemediationProgress({ current: 0, total: actions.length });
      const results: string[] = [];
      for (let index = 0; index < actions.length; index += 1) {
        const action = actions[index];
        try {
          const out = await api.post<{ ok: boolean; result: string }>("/error-logs/remediate", { action: action.key });
          results.push(`${action.label}: ${out.result}`);
        } catch (error) {
          const message = error instanceof Error ? error.message : String(error);
          results.push(`${action.label}: ${message}`);
        }
        setRemediationProgress({ current: index + 1, total: actions.length });
      }
      setRemediationResult(results.join(" — "));
      list.reload();
      summary.reload();
    });
  };

  const params: Record<string, string | undefined> = {
    level: level || undefined,
    source: source || undefined,
    kind: kind || undefined,
    status_code: statusCode || undefined,
    path_contains: pathSearch || undefined,
    fingerprint: fingerprint || undefined,
    date_from: from || undefined,
    date_to: to || undefined,
  };
  const list = usePagedList<ErrorLogEntry>("/error-logs", params);
  const summary = useFetch<ErrorLogSummaryRow[]>(
    () => api.get<ErrorLogSummaryRow[]>("/error-logs/summary?days=7"),
    "errorlog-summary",
  );

  const openDetail = (row: ErrorLogEntry) => {
    setDetailId(row.id);
    setDetail(null);
    runDetail(async () => {
      const full = await api.get<ErrorLogEntry>(`/error-logs/${row.id}`);
      setDetail(full);
    });
  };

  const clearAll = () => {
    if (!window.confirm(t("مسح سجل الأخطاء بالكامل؟ لا يمكن التراجع."))) return;
    runClear(async () => {
      await api.del("/error-logs");
      list.reload();
      summary.reload();
    });
  };

  const clearBefore = () => {
    const cutoff = window.prompt(t("مسح ما أقدم من تاريخ (YYYY-MM-DD):"), "");
    if (!cutoff) return;
    if (!/^\d{4}-\d{2}-\d{2}$/.test(cutoff.trim())) {
      setClearError(t("صيغة التاريخ غير صحيحة — استخدم YYYY-MM-DD"));
      return;
    }
    setClearError(null);
    runClear(async () => {
      await api.del(`/error-logs?before=${cutoff.trim()}`);
      list.reload();
      summary.reload();
    });
  };

  const afterFilters = () => {
    setView("list");
    list.reload();
    summary.reload();
  };

  return (
    <>
      <PageHeader title={t("سجل الأخطاء")}>
        <button type="button" className="btn btn-sm btn-primary" onClick={runAllRemediation} disabled={remediating}>
          {remediating && remediationProgress
            ? `${t("جارٍ الإصلاح")} ${remediationProgress.current}/${remediationProgress.total}`
            : remediating
              ? t("جارٍ الإصلاح")
              : t("الإصلاح الذاتي")}
        </button>
        <button type="button" className="btn btn-sm" onClick={afterFilters}>
          {t("تحديث")}
        </button>
        <button type="button" className="btn btn-sm btn-delete" onClick={clearAll} disabled={clearing}>
          {clearing ? "…" : t("مسح الكل")}
        </button>
      </PageHeader>

      {remediationError && <Alert>{remediationError}</Alert>}
      {remediationResult && (
        <div dir="rtl" className="card card-pad" style={{ marginBottom: 12, background: "var(--ok-bg)", color: "var(--ok)" }}>
          ✅ {remediationResult}
        </div>
      )}

      <div className="card card-pad" style={{ marginBottom: 12, display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <button type="button" className={`btn btn-sm${view === "list" ? " btn-primary" : ""}`} onClick={() => setView("list")}>
          {t("الأحدث")}
        </button>
        <button type="button" className={`btn btn-sm${view === "summary" ? " btn-primary" : ""}`} onClick={() => setView("summary")}>
          {t("الأسباب المتكررة")}
        </button>
        <span style={{ flex: 1 }} />
        <button type="button" className="btn btn-sm" onClick={clearBefore} disabled={clearing}>
          {t("مسح ما أقدم من تاريخ")}
        </button>
      </div>
      {(clearError || clearActionError) && <Alert>{clearError ?? clearActionError}</Alert>}

      {view === "list" && (
        <>
          <div className="card card-pad range-bar" style={{ marginBottom: 14 }}>
            <label className="range-field">
              <span className="field-label">{t("المستوى")}</span>
              <select value={level} onChange={(e) => setLevel(e.target.value)}>
                <option value="">{t("الكل")}</option>
                <option value="error">{t("خطأ")}</option>
                <option value="warning">{t("تحذير")}</option>
                <option value="info">{t("معلومة")}</option>
              </select>
            </label>
            <label className="range-field">
              <span className="field-label">{t("المصدر")}</span>
              <select value={source} onChange={(e) => setSource(e.target.value)}>
                <option value="">{t("الكل")}</option>
                {SOURCES.map((v) => <option key={v} value={v}>{t(SOURCE_LABEL[v])}</option>)}
              </select>
            </label>
            <label className="range-field">
              <span className="field-label">{t("النوع")}</span>
              <select value={kind} onChange={(e) => setKind(e.target.value)}>
                <option value="">{t("الكل")}</option>
                {KINDS.map((v) => <option key={v} value={v}>{t(KIND_LABEL[v])}</option>)}
              </select>
            </label>
            <label className="range-field">
              <span className="field-label">{t("الحالة")}</span>
              <input dir="ltr" type="number" placeholder="404" value={statusCode} onChange={(e) => setStatusCode(e.target.value)} />
            </label>
            <label className="range-field">
              <span className="field-label">{t("بحث بالمسار")}</span>
              <input dir="ltr" type="text" placeholder="/payments" value={pathSearch} onChange={(e) => setPathSearch(e.target.value)} />
            </label>
            <label className="range-field">
              <span className="field-label">{t("من تاريخ")}</span>
              <input type="date" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} />
            </label>
            <label className="range-field">
              <span className="field-label">{t("إلى تاريخ")}</span>
              <input type="date" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} />
            </label>
          </div>
          {fingerprint && (
            <Alert kind="info">
              {t("مُصفّى بالبصمة")} <code dir="ltr">{fingerprint.slice(0, 12)}…</code>{" "}
              <button type="button" className="linklike" onClick={() => setFingerprint("")}>{t("إلغاء")}</button>
            </Alert>
          )}
          <Alert>{list.error}</Alert>
          <div className="card table-wrap">
            {list.loading && !list.data ? (
              <Loading />
            ) : list.data && list.data.length > 0 ? (
              <table>
                <thead>
                  <tr>
                    <th>{t("الوقت")}</th>
                    <th>{t("المستوى")}</th>
                    <th>{t("المصدر")}</th>
                    <th>{t("النوع")}</th>
                    <th>{t("المسار")}</th>
                    <th>{t("المستخدم")}</th>
                    <th>{t("الرسالة")}</th>
                  </tr>
                </thead>
                <tbody>
                  {list.data.map((x) => (
                    <tr key={x.id} style={{ cursor: "pointer" }} onClick={() => openDetail(x)} title={t("اضغط للتفاصيل الكاملة")}>
                      <td>{dateTime(x.created_at)}</td>
                      <td>
                        <span className={`badge ${x.level === "error" ? "badge-off" : "badge-confirmed"}`}>
                          {x.level === "error" ? t("خطأ") : x.level === "warning" ? t("تحذير") : t("معلومة")}
                        </span>
                      </td>
                      <td>{t(SOURCE_LABEL[x.source] ?? x.source)}</td>
                      <td>{t(KIND_LABEL[x.kind] ?? x.kind)}</td>
                      <td dir="ltr">
                        {x.method ? `${x.method} ` : ""}
                        {x.path ?? "—"}
                        {x.status_code ? ` → ${x.status_code}` : ""}
                      </td>
                      <td dir="ltr">{x.username ?? "—"}</td>
                      <td>{(x.message ?? "").slice(0, 80)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <Empty>{fingerprint ? t("لا أخطاء بهذه البصمة.") : t("لا توجد أخطاء مطابقة — مبروك 🎉")}</Empty>
            )}
            <Pager list={list} />
          </div>
        </>
      )}

      {view === "summary" && (
        <div className="card table-wrap">
          {summary.loading && !summary.data ? (
            <Loading />
          ) : summary.data && summary.data.length > 0 ? (
            <table>
              <thead>
                <tr>
                  <th>{t("التكرار")}</th>
                  <th>{t("النوع")}</th>
                  <th>{t("الاستثناء")}</th>
                  <th>{t("المسار")}</th>
                  <th>{t("آخر ظهور")}</th>
                  <th>{t("الإجراء المقترح")}</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {summary.data.map((s) => (
                  <tr key={s.fingerprint}>
                    <td className="num">
                      <span className={`badge ${s.count > 5 ? "badge-off" : "badge-confirmed"}`}>{s.count}×</span>
                    </td>
                    <td>{t(KIND_LABEL[s.kind] ?? s.kind)}</td>
                    <td dir="ltr">{s.exception_type ?? "—"}</td>
                    <td dir="ltr">{s.path ?? "—"}</td>
                    <td>{s.last_seen ? dateTime(s.last_seen) : "—"}</td>
                    <td style={{ maxWidth: 320 }}>{s.suggestion ?? "—"}</td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => { setFingerprint(s.fingerprint); setView("list"); }}
                      >
                        {t("عرض السجلات")}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty>{t("لا أخطاء في آخر 7 أيام — مبروك 🎉")}</Empty>
          )}
        </div>
      )}

      {detailId !== null && (
        <Modal title={t("تفاصيل الخطأ")} onClose={() => { setDetailId(null); setDetail(null); }} wide>
          {detailError && <Alert>{detailError}</Alert>}
          {detailBusy && <Loading />}
          {!detailBusy && detail && (
            <div style={{ display: "grid", gap: 10 }}>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                <span className={`badge ${detail.level === "error" ? "badge-off" : "badge-confirmed"}`}>
                  {detail.level === "error" ? t("خطأ") : t("تحذير")}
                </span>
                <span className="badge badge-confirmed">{t(SOURCE_LABEL[detail.source] ?? detail.source)}</span>
                <span className="badge badge-confirmed">{t(KIND_LABEL[detail.kind] ?? detail.kind)}</span>
                {detail.status_code ? <span className="badge badge-off">{detail.status_code}</span> : null}
                <span className="muted" dir="ltr">{dateTime(detail.created_at)}</span>
              </div>
              <div>
                <div className="field-label">{t("الرسالة")}</div>
                <div dir="ltr" style={{ whiteSpace: "pre-wrap", wordBreak: "break-word" }}>{detail.message ?? "—"}</div>
              </div>
              {detail.exception_type && (
                <div>
                  <div className="field-label">{t("الاستثناء")}</div>
                  <div dir="ltr">{detail.exception_type}</div>
                </div>
              )}
              <div>
                <div className="field-label">{t("المسار")}</div>
                <div dir="ltr">{detail.method} {detail.path ?? "—"} {detail.status_code ? `→ ${detail.status_code}` : ""}</div>
              </div>
              <div>
                <div className="field-label">{t("المستخدم")}</div>
                <div dir="ltr">{detail.username ?? "—"}</div>
              </div>
              {detail.request_body && (
                <div>
                  <div className="field-label">{t("جسم الطلب (مُعقّم)")}</div>
                  <pre dir="ltr" style={{ whiteSpace: "pre-wrap", wordBreak: "break-word", background: "var(--card-2, #f6f7f9)", padding: 8, borderRadius: 8, maxHeight: 200, overflow: "auto" }}>
                    {detail.request_body}
                  </pre>
                </div>
              )}
              {detail.traceback && (
                <div>
                  <div className="field-label">{t("الأثر الكامل (Traceback)")}</div>
                  <pre dir="ltr" style={{ whiteSpace: "pre-wrap", wordBreak: "break-word", background: "var(--card-2, #f6f7f9)", padding: 8, borderRadius: 8, maxHeight: 300, overflow: "auto" }}>
                    {detail.traceback}
                  </pre>
                </div>
              )}
              <div>
                <div className="field-label">{t("بصمة التجميع")}</div>
                <code dir="ltr">{detail.fingerprint}</code>
              </div>
            </div>
          )}
        </Modal>
      )}
    </>
  );
}
