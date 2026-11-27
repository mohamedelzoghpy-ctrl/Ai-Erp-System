// Thin fetch wrapper. Docker proxies /api/*; standalone deployments can set the API origin.

const BASE = import.meta.env.VITE_API_BASE_URL ?? "/api";
const API_URL = (path: string) => `${BASE.replace(/\/$/, "")}${path}`;
const TOKEN_KEY = "erp_token";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

let token: string | null = localStorage.getItem(TOKEN_KEY);
let onUnauthorized: (() => void) | null = null;

export function getToken() {
  return token;
}

export function setToken(value: string | null) {
  token = value;
  if (value) localStorage.setItem(TOKEN_KEY, value);
  else localStorage.removeItem(TOKEN_KEY);
}

export function setUnauthorizedHandler(fn: (() => void) | null) {
  onUnauthorized = fn;
}

let onLicenseExpired: (() => void) | null = null;
export function setLicenseExpiredHandler(fn: (() => void) | null) {
  onLicenseExpired = fn;
}

function messageFromDetail(status: number, detail: unknown): string {
  const msg = typeof detail === "string" ? detail : "";
  if (msg.includes("انتهت رخصة") && onLicenseExpired) onLicenseExpired();
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    // FastAPI validation errors: [{loc: [...], msg: "..."}]
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) => {
        const field = Array.isArray(d.loc) ? String(d.loc[d.loc.length - 1]) : "";
        return field ? `${field}: ${d.msg}` : String(d.msg);
      })
      .join("، ");
  }
  if (status === 403) return "ليس لديك صلاحية لهذا الإجراء";
  if (status === 401) return "انتهت الجلسة، سجّل الدخول من جديد";
  if (status === 413) return "الملف أكبر من الحد المسموح (8MB) — قسّم الملف إلى أجزاء أصغر ثم أعد المحاولة";
  if (status === 0) return "تعذّر الاتصال بالخادم، تحقق من الشبكة";
  return `حدث خطأ غير متوقع (${status})`;
}

async function request<T>(method: string, path: string, body?: unknown, form?: URLSearchParams, onHeaders?: (h: Headers) => void, extraHeaders?: Record<string, string>): Promise<T> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (extraHeaders) Object.assign(headers, extraHeaders);
  let payload: BodyInit | undefined;
  if (form) {
    headers["Content-Type"] = "application/x-www-form-urlencoded";
    payload = form;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }

  let res: Response;
  try {
    res = await fetch(API_URL(path), { method, headers, body: payload });
  } catch {
    // الإصلاح الذاتي — الطبقة 1: فشل الشبكة العابر على GET يُعاد مرة واحدة تلقائيًا
    // (مثال: الخادم يستيقظ من نوم الجهاز). عمليات الكتابة لا تُعاد — خطر الازدواج.
    if (method === "GET") {
      await new Promise((r) => setTimeout(r, 400));
      try {
        res = await fetch(API_URL(path), { method, headers, body: payload });
      } catch {
        throw new ApiError(0, "تعذّر الاتصال بالخادم، تحقق من الشبكة");
      }
    } else {
      throw new ApiError(0, "تعذّر الاتصال بالخادم، تحقق من الشبكة");
    }
  }

  onHeaders?.(res.headers);
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }

  if (!res.ok) {
    // A 401 on any call except login means the session is gone.
    if (res.status === 401 && path !== "/auth/login" && onUnauthorized) onUnauthorized();
    const detail = (data as { detail?: unknown } | null)?.detail;
    throw new ApiError(res.status, messageFromDetail(res.status, detail));
  }
  return data as T;
}

/** Fetches a file from an authenticated endpoint as a Blob (Bearer auth, proper error handling). */
export async function fetchBlob(path: string, init?: { method?: string; body?: string }): Promise<Blob> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (init?.body) headers["Content-Type"] = "application/json";
  let res: Response;
  try {
    res = await fetch(API_URL(path), { headers, method: init?.method ?? "GET", body: init?.body });
  } catch {
    throw new ApiError(0, "تعذّر الاتصال بالخادم، تحقق من الشبكة");
  }
  if (!res.ok) {
    if (res.status === 401 && onUnauthorized) onUnauthorized();
    let detail: unknown = null;
    try {
      detail = ((await res.json()) as { detail?: unknown }).detail;
    } catch {
      detail = null; // error body was not JSON
    }
    throw new ApiError(res.status, messageFromDetail(res.status, detail));
  }
  return res.blob();
}

/** Downloads a file from an authenticated endpoint (a plain link cannot send the Bearer token). */
async function download(path: string, fallbackName: string): Promise<void> {
  const blob = await fetchBlob(path);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fallbackName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** Fetches a document (PDF) with the Bearer token and sends it to the browser print dialog via a hidden iframe. */
async function printPdf(path: string): Promise<void> {
  const blob = await fetchBlob(path);
  const objUrl = URL.createObjectURL(blob);
  const iframe = document.createElement("iframe");
  iframe.style.position = "fixed";
  iframe.style.right = "0";
  iframe.style.bottom = "0";
  iframe.style.width = "0";
  iframe.style.height = "0";
  iframe.style.border = "0";
  iframe.src = objUrl;
  document.body.appendChild(iframe);
  iframe.onload = () => {
    try {
      iframe.contentWindow?.focus();
      iframe.contentWindow?.print();
    } catch {
      window.open(objUrl, "_blank");
    }
    setTimeout(() => {
      iframe.remove();
      URL.revokeObjectURL(objUrl);
    }, 60_000);
  };
}

export interface TransferProgress {
  loaded: number;
  total: number;
  pct: number;
}

/** Multipart POST over XMLHttpRequest so the UI can show real upload bytes + speed. */
function uploadRequest<T>(path: string, body: FormData, opts?: { onProgress?: (p: TransferProgress) => void; signal?: AbortSignal }): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", API_URL(path));
    if (token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    if (opts?.onProgress && xhr.upload) {
      xhr.upload.onprogress = (e: ProgressEvent) => {
        if (!e.lengthComputable) return;
        opts.onProgress?.({ loaded: e.loaded, total: e.total, pct: e.total ? (e.loaded / e.total) * 100 : 0 });
      };
      // Small payloads may finish before a progress event; mark them complete.
      xhr.upload.onload = (e: ProgressEvent) => {
        const total = e.lengthComputable ? e.total : bodyByteSize(body);
        opts.onProgress?.({ loaded: total, total, pct: 100 });
      };
    }
    const abort = () => xhr.abort();
    if (opts?.signal) {
      if (opts.signal.aborted) return reject(new DOMException("Aborted", "AbortError"));
      opts.signal.addEventListener("abort", abort, { once: true });
    }
    const done = () => opts?.signal?.removeEventListener("abort", abort);
    xhr.onload = () => {
      done();
      let data: unknown = null;
      try {
        data = xhr.responseText ? JSON.parse(xhr.responseText) : null;
      } catch {
        data = null;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(data as T);
        return;
      }
      if (xhr.status === 401 && path !== "/auth/login" && onUnauthorized) onUnauthorized();
      const detail = (data as { detail?: unknown } | null)?.detail;
      reject(new ApiError(xhr.status, messageFromDetail(xhr.status, detail)));
    };
    xhr.onerror = () => {
      done();
      reject(new ApiError(0, "تعذّر الاتصال بالخادم، تحقق من الشبكة"));
    };
    xhr.onabort = () => {
      done();
      reject(new DOMException("Aborted", "AbortError"));
    };
    xhr.send(body);
  });
}

function bodyByteSize(body: FormData): number {
  let total = 0;
  body.forEach((value) => {
    if (typeof value === "string") total += value.length;
    else total += value.size;
  });
  return total;
}

export const api = {
  download,
  printPdf,
  get: <T>(path: string) => request<T>("GET", path),
  /** One page of a list endpoint plus the total number of matches (X-Total-Count). */
  getPage: async <T>(path: string): Promise<{ items: T[]; total: number; stockTotals?: { qty: number; cost: number; sale: number } }> => {
    let total = 0;
    let stockTotals: { qty: number; cost: number; sale: number } | undefined;
    const items = await request<T[]>("GET", path, undefined, undefined, (h) => {
      total = Number(h.get("X-Total-Count") ?? 0);
      if (h.get("X-Stock-Qty") !== null) {
        stockTotals = { qty: Number(h.get("X-Stock-Qty")), cost: Number(h.get("X-Stock-Cost-Value")), sale: Number(h.get("X-Stock-Sale-Value")) };
      }
    });
    return { items, total: total || items.length, stockTotals };
  },
  post: <T>(path: string, body?: unknown, opts?: { headers?: Record<string, string> }) => request<T>("POST", path, body, undefined, undefined, opts?.headers),
  patch: <T>(path: string, body: unknown) => request<T>("PATCH", path, body),
  put: <T>(path: string, body: unknown) => request<T>("PUT", path, body),
  del: (path: string) => request<void>("DELETE", path),
  upload: <T>(path: string, file: File, opts?: { onProgress?: (p: TransferProgress) => void; signal?: AbortSignal }): Promise<T> => {
    const fd = new FormData();
    fd.append("file", file);
    return uploadRequest<T>(path, fd, opts);
  },
  /** Multipart POST (files + form fields) with optional upload progress. */
  postForm: <T>(path: string, formData: FormData, opts?: { onProgress?: (p: TransferProgress) => void; signal?: AbortSignal }): Promise<T> =>
    uploadRequest<T>(path, formData, opts),
  /** رفع ملف مع حقول نموذج إضافية (multipart) — يستخدمه مستندات الموظفين. */
  uploadForm: <T>(path: string, formData: FormData, opts?: { onProgress?: (p: TransferProgress) => void; signal?: AbortSignal }): Promise<T> =>
    uploadRequest<T>(path, formData, opts),
  login: (username: string, password: string) =>
    request<{ access_token: string }>("POST", "/auth/login", undefined, new URLSearchParams({ username, password })),
};

/** Builds "?a=1&b=2" from defined, non-empty values. */
export function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "" && v !== false) p.set(k, String(v));
  }
  const s = p.toString();
  return s ? `?${s}` : "";
}
