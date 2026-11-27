import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";

export function useNow(intervalMs = 60_000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(timer);
  }, [intervalMs]);
  return now;
}

export interface Fetched<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
  reload: () => void;
}

/** Runs `fn` on mount and whenever `key` changes. Ignores results of superseded calls. */
export function useFetch<T>(fn: () => Promise<T>, key: string): Fetched<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const [resolvedRequest, setResolvedRequest] = useState<string | null>(null);
  const fnRef = useRef(fn);
  const requestKey = `${key}#${tick}`;

  useEffect(() => {
    fnRef.current = fn;
  }, [fn]);

  useEffect(() => {
    let cancelled = false;
    fnRef
      .current()
      .then((d) => {
        if (cancelled) return;
        setData(d);
        setError(null);
      })
      .catch((e: Error) => {
        if (!cancelled) setError(e.message);
      })
      .finally(() => {
        if (!cancelled) setResolvedRequest(requestKey);
      });
    return () => {
      cancelled = true;
    };
  }, [requestKey]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { data, error, loading: resolvedRequest !== requestKey, reload };
}

/** Tracks a pending async action (button click) and its error. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError((e as Error).message);
      return undefined;
    } finally {
      setBusy(false);
    }
  }, []);

  return { busy, error, setError, run };
}

export const PAGE_SIZE = 50;

export interface PagedList<T> {
  data: T[] | null;
  total: number;
  page: number;
  pages: number;
  pageSize: number;
  setPage: (p: number) => void;
  error: string | null;
  loading: boolean;
  reload: () => void;
  /** Optional response extras captured from headers (e.g. X-Stock-* aggregates). */
  stockTotals?: { qty: number; cost: number; sale: number };
}

/** Paginated list: `params` are the filters (a change returns to page 1). `enabled=false` defers fetching. */
export function usePagedList<T>(
  path: string,
  params: Record<string, string | number | boolean | undefined | null>,
  enabled = true,
  pageSize = PAGE_SIZE,
): PagedList<T> {
  const filterKey = path + JSON.stringify(params);
  const [state, setState] = useState({ key: filterKey, page: 1 });
  const page = state.key === filterKey ? state.page : 1; // filters changed -> first page
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "" && v !== false) sp.set(k, String(v));
  sp.set("limit", String(pageSize));
  sp.set("skip", String((page - 1) * pageSize));
  const f = useFetch(() => (enabled ? api.getPage<T>(`${path}?${sp.toString()}`) : Promise.resolve(null)), `${filterKey}#${page}#${enabled}#${pageSize}`);
  const total = f.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / pageSize));
  return {
    data: f.data ? f.data.items : null,
    total,
    page,
    pages,
    pageSize,
    setPage: (p) => setState({ key: filterKey, page: Math.min(Math.max(1, p), pages) }),
    error: f.error,
    loading: f.loading,
    reload: f.reload,
    stockTotals: f.data?.stockTotals,
  };
}
