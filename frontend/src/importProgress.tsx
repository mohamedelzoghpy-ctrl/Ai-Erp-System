import { useCallback, useRef, useState } from "react";
import { ApiError, api } from "./api";
import { num } from "./format";
import { useI18n } from "./i18n";

/** Live snapshot of a background import job, as returned by GET …/jobs/{id}. */
export interface JobSnapshot {
  job_id: string;
  status: "queued" | "running" | "done" | "error";
  phase?: string | null;
  label?: string;
  pct: number;
  done: number;
  total: number;
  eta_seconds: number | null;
  elapsed_seconds: number;
  result?: unknown;
  error?: string | null;
}

export interface ImportProgressState {
  phase: "upload" | "processing" | "done";
  pct: number;
  loadedBytes?: number;
  totalBytes?: number;
  speedBps?: number;
  doneRows?: number;
  totalRows?: number;
  etaSeconds?: number | null;
  elapsedSeconds: number;
}

export interface JobRunOptions<T> {
  /** POST endpoint that starts the job (returns { job_id }). */
  path: string;
  /** Multipart fields (kind, preview, url, …). Booleans are sent as 1/0. */
  fields: Record<string, string | number | boolean | undefined | null>;
  /** The workbook to upload; omit for URL-based imports. */
  file?: File | null;
  /** Builds the polling endpoint from the job id. */
  poll: (jobId: string) => string;
  /** Initial row estimate (used to show a useful bar before the first poll). */
  rowsHint?: number;
  /** Unused placeholder so callers can pass through generic result typing. */
  __result?: T;
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Runs an Excel import as a background job and exposes upload/processing progress.
 * Upload percentages and ETA come from real XHR bytes; processing percentages, row
 * counts and ETA come from the server-side job that walks the workbook row by row.
 */
export function useImportProgress() {
  const [state, setState] = useState<ImportProgressState | null>(null);
  const [busy, setBusy] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const lastRef = useRef<ImportProgressState | null>(null);

  const reset = useCallback(() => {
    setState(null);
    lastRef.current = null;
  }, []);

  const cancel = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  const set = useCallback((next: ImportProgressState) => {
    lastRef.current = next;
    setState(next);
  }, []);

  const runJob = useCallback(
    async <T,>(opts: JobRunOptions<T>): Promise<T | null> => {
      const controller = new AbortController();
      abortRef.current = controller;
      setBusy(true);
      const t0 = performance.now();
      try {
        const fd = new FormData();
        for (const [key, value] of Object.entries(opts.fields)) {
          if (value === undefined || value === null) continue;
          fd.append(key, typeof value === "boolean" ? (value ? "1" : "0") : String(value));
        }
        if (opts.file) fd.append("file", opts.file);

        const initialPct = opts.file ? 0 : 0.5;
        set({
          phase: opts.file ? "upload" : "processing",
          pct: initialPct,
          elapsedSeconds: 0,
          doneRows: 0,
          totalRows: opts.rowsHint || 0,
          etaSeconds: null,
        });

        const created = await api.postForm<{ job_id: string }>(opts.path, fd, {
          signal: controller.signal,
          onProgress: (p) => {
            if (!opts.file) return;
            const elapsed = Math.max((performance.now() - t0) / 1000, 0.001);
            const speed = p.loaded / elapsed;
            const remaining = Math.max(p.total - p.loaded, 0);
            set({
              phase: "upload",
              pct: Math.min(p.pct, 99.5),
              loadedBytes: p.loaded,
              totalBytes: p.total,
              speedBps: speed,
              etaSeconds: speed > 1 ? Math.ceil(remaining / speed) : null,
              elapsedSeconds: Math.round(elapsed),
            });
          },
        });

        let snap = await api.get<JobSnapshot>(opts.poll(created.job_id));
        while (snap.status === "queued" || snap.status === "running") {
          if (controller.signal.aborted) return null;
          const pct = Math.max(0.5, Math.min(snap.pct, 99.5));
          set({
            phase: "processing",
            pct,
            doneRows: snap.done,
            totalRows: snap.total || opts.rowsHint || 0,
            etaSeconds: snap.eta_seconds,
            elapsedSeconds: snap.elapsed_seconds,
          });
          await sleep(400);
          if (controller.signal.aborted) return null;
          snap = await api.get<JobSnapshot>(opts.poll(created.job_id));
        }

        set({
          phase: "done",
          pct: 100,
          doneRows: snap.total || snap.done,
          totalRows: snap.total || opts.rowsHint || 0,
          etaSeconds: 0,
          elapsedSeconds: snap.elapsed_seconds,
        });
        if (snap.status === "error") throw new ApiError(400, snap.error || "تعذّر إتمام الاستيراد");
        return snap.result as T;
      } catch (err) {
        if ((err as { name?: string })?.name === "AbortError") return null;
        throw err;
      } finally {
        abortRef.current = null;
        setBusy(false);
      }
    },
    [set],
  );

  return { state, busy, runJob, cancel, reset };
}

export function formatBytes(bytes?: number): string {
  if (bytes == null) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

/** Progress card: percentage, row/byte counters, elapsed time and ETA. */
export function ImportProgress({ state, onCancel }: { state: ImportProgressState | null; onCancel?: () => void }) {
  const { t } = useI18n();
  if (!state) return null;
  const pct = Math.max(0, Math.min(100, Math.round(state.pct)));
  const label =
    state.phase === "upload"
      ? t("جارٍ رفع الملف…")
      : state.phase === "processing"
        ? t("جارٍ فحص البيانات واستيرادها…")
        : t("اكتمل الرفع");
  const eta = state.etaSeconds;
  return (
    <div
      className="card"
      style={{ padding: "10px 12px", marginTop: 8, border: "1px solid #d6e2f5", background: "#f7faff", borderRadius: 10 }}
      aria-live="polite"
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10 }}>
        <b style={{ fontSize: 13 }}>{label}</b>
        <b dir="ltr" style={{ fontSize: 16, color: state.phase === "done" ? "#1b5e20" : "#1d4ed8" }}>
          {pct}%
        </b>
      </div>
      <div
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
        style={{ height: 8, background: "#e3e9f3", borderRadius: 999, overflow: "hidden", marginTop: 6 }}
      >
        <div
          style={{
            width: `${pct}%`,
            height: "100%",
            borderRadius: 999,
            background: state.phase === "done" ? "#22a06b" : "linear-gradient(90deg,#2f6fed,#22a06b)",
            transition: "width .25s ease",
          }}
        />
      </div>
      <div
        className="muted"
        style={{ display: "flex", gap: 14, flexWrap: "wrap", marginTop: 6, fontSize: 12 }}
      >
        {state.phase === "upload" && state.totalBytes ? (
          <span dir="ltr">
            {formatBytes(state.loadedBytes)} / {formatBytes(state.totalBytes)}
            {state.speedBps ? ` · ${formatBytes(state.speedBps)}/s` : ""}
          </span>
        ) : null}
        {state.phase === "processing" && state.totalRows ? (
          <span>
            {t("الصفوف: ")}
            {num(state.doneRows ?? 0)} / {num(state.totalRows)}
          </span>
        ) : null}
        <span>
          {t("الوقت المنقضي: ")}
          {num(state.elapsedSeconds)}
          {t(" ث")}
        </span>
        {state.phase !== "done" && eta != null ? (
          <span>
            {t("الوقت المتوقع: ")}
            {num(eta)}
            {t(" ث")}
          </span>
        ) : null}
        {onCancel && state.phase !== "done" ? (
          <button type="button" className="btn btn-sm" onClick={onCancel} style={{ marginInlineStart: "auto" }}>
            {t("إلغاء")}
          </button>
        ) : null}
      </div>
    </div>
  );
}
