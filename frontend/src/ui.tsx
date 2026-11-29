import { useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "./api";
import { productImageUrl } from "./imageToken";
import { statusLabel } from "./format";
import { useI18n } from "./i18n";
import type { OrderStatus, Product } from "./types";

function NoImage() {
  const { t } = useI18n();
  return <div className="product-thumb-empty" aria-label={t("common.noImage")}>📦</div>;
}

/** صورة مصغّرة للمنتج: مرفوعة (bytea عبر /products/{id}/image بتوكن صور قصير) أو رابط إنترنت — أو 📦 */
export function ProductThumb({ product }: { product: Product }) {
  const [failed, setFailed] = useState(false);
  const [src, setSrc] = useState<string | null>(product.image_uploaded ? null : product.image_url || null);
  useEffect(() => {
    if (!product.image_uploaded) return;
    let alive = true;
    productImageUrl(product.id).then((url) => {
      if (alive) setSrc(url);
    });
    return () => {
      alive = false;
    };
  }, [product.image_uploaded, product.id]);
  if (!src || failed) return <NoImage />;
  return (
    <img
      className="product-thumb"
      src={src}
      alt={product.name}
      loading="lazy"
      onError={() => setFailed(true)}
    />
  );
}

export function PageHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="page-header">
      <h1>{title}</h1>
      <div className="page-actions">{children}</div>
    </div>
  );
}

export function Alert({ children, kind = "error" }: { children: ReactNode; kind?: "error" | "info" }) {
  if (!children) return null;
  return (
    <div className={`alert alert-${kind}`} role={kind === "error" ? "alert" : "status"}>
      {children}
    </div>
  );
}

export function Loading() {
  const { t } = useI18n();
  return <div className="muted pad">{t("common.loading")}</div>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function StatusBadge({ status }: { status: OrderStatus }) {
  const { lang } = useI18n();
  return <span className={`badge badge-${status}`}>{statusLabel(status, lang)}</span>;
}

/** حالة التفعيل الموحدة في كل الشاشات: «نشط» / «موقوف». */
export function ActiveBadge({ active }: { active: boolean }) {
  const { t } = useI18n();
  return (
    <span className={`badge ${active ? "badge-active" : "badge-inactive"}`}>
      <span className="status-dot" />
      {active ? t("common.active") : t("common.suspended")}
    </span>
  );
}

const PAY_LABEL = {
  paid: { ar: "مسددة", en: "Paid" },
  partial: { ar: "سداد جزئي", en: "Partially paid" },
  unpaid: { ar: "غير مسددة", en: "Unpaid" },
} as const;

/** Settlement state of a committed invoice / purchase order (nothing for drafts and cancelled orders). */
export function PaymentBadge({ status }: { status?: "paid" | "partial" | "unpaid" | null }) {
  const { lang } = useI18n();
  if (!status) return <span className="muted">—</span>;
  const cls = status === "paid" ? "badge-confirmed" : status === "partial" ? "badge-draft" : "badge-off";
  return <span className={`badge ${cls}`}>{PAY_LABEL[status][lang]}</span>;
}

export function Modal({
  title,
  onClose,
  children,
  wide,
  fullscreen,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  wide?: boolean;
  fullscreen?: boolean;
}) {
  const { t } = useI18n();
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal${wide ? " modal-wide" : ""}${fullscreen ? " modal-fullscreen" : ""}`} role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-head">
          <h2>{title}</h2>
          <button className="icon-btn" onClick={onClose} aria-label={t("common.close")}>
            ✕
          </button>
        </div>
        <div className="modal-body">{children}</div>
      </div>
    </div>
  );
}

export function Field({
  label,
  children,
  hint,
}: {
  label: string;
  children: ReactNode;
  hint?: string;
}) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
      {hint && <span className="field-hint">{hint}</span>}
    </label>
  );
}

/** Looks up a name by id in a list, falling back to "#id". */
export function nameOf<T extends { id: number; name: string }>(list: T[] | null | undefined, id: number | null | undefined) {
  if (id == null) return "—";
  return list?.find((x) => x.id === id)?.name ?? `#${id}`;
}

/** Previous/next controls under a paginated table; hidden when everything fits on one page. */
export function Pager({ list, style }: { list: { page: number; pages: number; total: number; pageSize?: number; setPage: (p: number) => void }; style?: React.CSSProperties }) {
  const { lang } = useI18n();
  if (list.pages <= 1) return null;
  const pageSize = list.pageSize ?? 50;
  const first = list.total ? (list.page - 1) * pageSize + 1 : 0;
  const last = Math.min(list.page * pageSize, list.total);
  return (
    <div className="pager ls-pager" style={{ display: "flex", gap: 10, alignItems: "center", justifyContent: "center", padding: 12, ...style }}>
      <button className="btn btn-sm" disabled={list.page <= 1} onClick={() => list.setPage(1)}>
        {lang === "ar" ? "الأولى" : "First"}
      </button>
      <button className="btn btn-sm" disabled={list.page <= 1} onClick={() => list.setPage(list.page - 1)}>
        {lang === "ar" ? "السابق" : "Previous"}
      </button>
      <span className="muted ls-pager-status">
        {lang === "ar"
          ? `صفحة ${list.page} من ${list.pages} · ${first}-${last} من ${list.total} منتج`
          : `Page ${list.page} of ${list.pages} · ${first}-${last} of ${list.total} products`}
      </span>
      <button className="btn btn-sm" disabled={list.page >= list.pages} onClick={() => list.setPage(list.page + 1)}>
        {lang === "ar" ? "التالي" : "Next"}
      </button>
      <button className="btn btn-sm" disabled={list.page >= list.pages} onClick={() => list.setPage(list.pages)}>
        {lang === "ar" ? "الأخيرة" : "Last"}
      </button>
    </div>
  );
}

/**
 * Search-as-you-type picker backed by a list endpoint (`?search=`), so it works with any number of records.
 * `value` is the chosen item (or null); the parent keeps it so it can use more than the id.
 */
export function Lookup<T extends { id: number }>({
  path,
  params,
  value,
  onChange,
  label,
  text,
  placeholder,
  autoFocus,
  onPicked,
  limit = 15,
  minSearchLength = 0,
  disabled = false,
  allResults = false,
}: {
  path: string;
  params?: Record<string, string | number | boolean>;
  value: T | null;
  onChange: (item: T | null) => void;
  label: (item: T) => string;
  text?: (item: T) => string;
  placeholder?: string;
  autoFocus?: boolean;
  /** يُستدعى بعد اختيار عنصر من القائمة (فأرة أو Enter) — لنقل التركيز للحقل التالي */
  onPicked?: () => void;
  /** أقصى عدد نتائج (حد endpoint الحالي 1000). */
  limit?: number;
  /** لا يبدأ البحث حتى يبلغ النص هذا الطول. */
  minSearchLength?: number;
  disabled?: boolean;
  /** تحميل جميع الصفحات المطابقة بدل الاقتصار على صفحة النتائج الأولى. */
  allResults?: boolean;
}) {
  const { t } = useI18n();
  const ph = placeholder ?? t("common.typeToSearch");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<T[]>([]);
  const [busy, setBusy] = useState(false);
  // التنقل بالأسهم داخل القائمة: الخيار المُشار إليه يُظلَّل أزرق (مثل باقي صناديق البحث)
  const [activeIdx, setActiveIdx] = useState(-1);
  const listRef = useRef<HTMLUListElement | null>(null);
  const paramsKey = JSON.stringify(params ?? {});

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    const t = setTimeout(() => {
      if (q.trim().length < minSearchLength) {
        setItems([]);
        setBusy(false);
        return;
      }
      setBusy(true);
      const sp = new URLSearchParams({ limit: String(limit) });
      for (const [k, v] of Object.entries(params ?? {})) sp.set(k, String(v));
      if (q.trim()) sp.set("search", q.trim());
      const load = async () => {
        if (!allResults) return api.get<T[]>(`${path}?${sp.toString()}`);
        sp.set("skip", "0");
        const first = await api.getPage<T>(`${path}?${sp.toString()}`);
        const pageCount = Math.ceil(first.total / limit);
        const rest = await Promise.all(Array.from({ length: Math.max(0, pageCount - 1) }, (_, page) => {
          const pageParams = new URLSearchParams(sp);
          pageParams.set("skip", String((page + 1) * limit));
          return api.getPage<T>(`${path}?${pageParams.toString()}`).then((result) => result.items);
        }));
        return [
          ...first.items,
          ...rest.flat(),
        ];
      };
      load()
        .then((r) => !cancelled && setItems(Array.isArray(r) ? r : []))
        .catch(() => !cancelled && setItems([]))
        .finally(() => !cancelled && setBusy(false));
    }, 200);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, open, path, paramsKey, limit, minSearchLength, allResults]);

  const shown = value ? (text ?? label)(value) : q;
  // تمرير القائمة للخيار المُشار إليه عند التنقل بالأسهم
  useEffect(() => {
    if (!open || activeIdx < 0 || !listRef.current) return;
    const el = listRef.current.children[activeIdx] as HTMLElement | undefined;
    el?.scrollIntoView({ block: "nearest" });
  }, [activeIdx, open]);
  const pick = (it: T) => {
    onChange(it);
    setQ("");
    setActiveIdx(-1);
    setOpen(false);
    onPicked?.();
  };
  return (
    <div className="lookup" style={{ position: "relative" }}>
      <input
        value={shown}
        placeholder={ph}
        disabled={disabled}
        autoFocus={autoFocus}
        aria-label={ph}
        role="combobox"
        aria-expanded={open}
        aria-activedescendant={open && activeIdx >= 0 ? `lookup-opt-${activeIdx}` : undefined}
        onFocus={() => { if (!disabled) setOpen(true); }}
        onBlur={() => setTimeout(() => { setOpen(false); setActiveIdx(-1); }, 150)}
        onChange={(e) => {
          if (value) onChange(null);
          setQ(e.target.value);
          setActiveIdx(-1);
          setOpen(true);
        }}
        onKeyDown={(e) => {
          if (!open || items.length === 0) {
            if (e.key === "ArrowDown" && items.length) { e.preventDefault(); setOpen(true); }
            return;
          }
          if (e.key === "ArrowDown") { e.preventDefault(); setActiveIdx((i) => Math.min(items.length - 1, i + 1)); }
          else if (e.key === "ArrowUp") { e.preventDefault(); setActiveIdx((i) => Math.max(0, i - 1)); }
          else if (e.key === "Enter") {
            e.preventDefault();
            const it = items[activeIdx] ?? (activeIdx < 0 ? items[0] : undefined);
            if (it) pick(it);
          }
          else if (e.key === "Escape") { setOpen(false); setActiveIdx(-1); }
        }}
      />
      {open && !value && (
        <ul
          ref={listRef}
          role="listbox"
          style={{ position: "absolute", insetInline: 0, top: "100%", zIndex: 20, margin: 0, padding: 4, listStyle: "none", background: "var(--surface, #fff)", border: "1px solid var(--border, #d8dde6)", borderRadius: 8, maxHeight: 240, overflow: "auto", boxShadow: "0 8px 24px rgba(0,0,0,.15)" }}
        >
          {busy && items.length === 0 && <li className="muted" style={{ padding: 8 }}>{t("common.searching")}</li>}
          {!busy && items.length === 0 && <li className="muted" style={{ padding: 8 }}>{q.trim().length < minSearchLength ? t("اكتب حرفًا واحدًا على الأقل لبدء البحث.") : t("common.noResults")}</li>}
          {items.map((it, i) => (
            <li
              key={it.id}
              id={`lookup-opt-${i}`}
              role="option"
              aria-selected={i === activeIdx}
              style={{
                padding: "7px 10px", cursor: "pointer", borderRadius: 6,
                ...(i === activeIdx ? { background: "#eff6ff", color: "#1d4ed8", fontWeight: 600 } : {}),
              }}
              onMouseDown={(e) => { e.preventDefault(); pick(it); }}
              onMouseEnter={() => setActiveIdx(i)}
            >
              {label(it)}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
