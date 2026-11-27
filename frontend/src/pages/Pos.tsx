import { useEffect, useRef, useState } from "react";
import { toast } from "../toast";
import { api, ApiError } from "../api";
import { useAuth } from "../auth";
import { useI18n } from "../i18n";
import { dateTime, discountedUnitPrice, METHOD_LABEL, methodLabel, money, num } from "../format";
import { useAction, useFetch, usePagedList } from "../hooks";
import { cacheProducts, cachedProducts, discardOfflineSale, offlineQueue, queueOfflineSale, syncOfflineQueue, type OfflineSale } from "../offline";
import type { Order, Party, PaymentMethod, Product, SalesRep, Warehouse } from "../types";
import { Alert, Empty, Field, Loading, Lookup, Modal, PageHeader, Pager, PaymentBadge } from "../ui";
import { printThermal, type ThermalLine } from "../escpos";

interface CartLine {
  product: Product;
  quantity: number;
  price: string;
  discountPct: string; // خصم السطر بنسبة مئوية (0-100) — السعر المرسل هو الفعلي
}

type DocumentType = "invoice" | "quotation";
type DiscountMode = "amount" | "percent";

interface Receipt {
  order_id: number;
  customer_name: string;
  total: string;
  paid: string;
  balance_due: string;
  document_type: DocumentType;
  created_at?: string;
  discount_amount?: string;
}

const WAREHOUSE_KEY = "pos.warehouse";
/** تهريب HTML لقيم المستخدم قبل حقنها في نافذة الطباعة */
const esc = (s: unknown) => String(s ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch] || ch));

/** تطبيع الأرقام من كل اللغات: الهندية «١٢٣» والفارسية «۱۲۳» → 123 لاتينية (طلب 2026-11-22). */
function normalizeDigits(s: string): string {
  return s
    .replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d)))
    .replace(/[۰-۹]/g, (d) => String("۰۱۲۳۴۵۶۷۸۹".indexOf(d)));
}
const PAYMENT_TEXT: Record<string, string> = { paid: "مدفوع", partial: "جزئي", unpaid: "غير مدفوع" };

function makeHoldId(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID().slice(0, 8)
    : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}

function distributeDiscount(lines: CartLine[], discountCents: number) {
  return lines.flatMap((line) => {
    const unitCents = Math.round(discountedUnitPrice(line.price, line.discountPct) * 100);
    const lineCents = Math.min(discountCents, unitCents * line.quantity);
    discountCents -= lineCents;
    const freeUnits = unitCents > 0 ? Math.min(line.quantity, Math.floor(lineCents / unitCents)) : 0;
    const partialCents = unitCents > 0 && freeUnits < line.quantity ? lineCents - freeUnits * unitCents : 0;
    const fullUnits = line.quantity - freeUnits - (partialCents > 0 ? 1 : 0);
    const result: { product_id: number; quantity: number; unit_price: string }[] = [];
    if (freeUnits) result.push({ product_id: line.product.id, quantity: freeUnits, unit_price: "0.00" });
    if (partialCents) result.push({ product_id: line.product.id, quantity: 1, unit_price: ((unitCents - partialCents) / 100).toFixed(2) });
    if (fullUnits) result.push({ product_id: line.product.id, quantity: fullUnits, unit_price: (unitCents / 100).toFixed(2) });
    return result;
  });
}
function remembered(): string {
  try {
    return localStorage.getItem(WAREHOUSE_KEY) ?? "";
  } catch {
    return "";
  }
}

/** دعم البحث الصوتي: Web Speech API في كروم/إيدج (عربي) — باقي المتصفحات بلا دعم. */
function speechRecognition(): any | null {
  const w = window as any;
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export default function Pos() {
  const { isManager, can } = useAuth();
  const { t } = useI18n();
  const warehouses = useFetch(
    () => api.get<Warehouse[]>("/warehouses?is_active=true&limit=500").then((ws) => ws.filter((w) => !w.is_transit)),
    "pos-wh",
  );
  const safes = useFetch(() => api.get<{ id: number; name: string; is_active: boolean }[]>("/safes"), "pos-safes");
  const [warehouse, setWarehouse] = useState(remembered());
  const [screen, setScreen] = useState<"history" | "new">("history");
  const [invSearch, setInvSearch] = useState("");
  const [documentType, setDocumentType] = useState<DocumentType>("invoice");
  const [safeId, setSafeId] = useState("");
  const [bankId, setBankId] = useState("");
  const invoices = usePagedList<Order>("/pos/invoices", { search: invSearch.trim() });
  const [cart, setCart] = useState<CartLine[]>([]);
  const [q, setQ] = useState("");
  const [customer, setCustomer] = useState<Party | null>(null);
  const reps = useFetch(() => api.get<SalesRep[]>("/reps?active_only=true"), "pos-reps");
  const [repId, setRepId] = useState("");
  const [method, setMethod] = useState<PaymentMethod>("cash");
  const [paidInput, setPaidInput] = useState("");
  const [tendered, setTendered] = useState("");
  const [quotationReceived, setQuotationReceived] = useState("");
  const [discountMode, setDiscountMode] = useState<DiscountMode>("amount");
  const [taxEnabled, setTaxEnabled] = useState(false);
  // نسبة الضريبة المطبقة (تُستعاد من الفاتورة عند التعديل — ليست دائمًا 14%)
  const [taxRatePct, setTaxRatePct] = useState(14);
  // عدد نسخ الطباعة: يُحفظ آخر اختيار في المتصفح (أصل + فورة شائعة) — يُطبَّق عند كل حفظ وطباعة
  const [printCopies, setPrintCopies] = useState(() => { try { return Math.min(10, Math.max(1, Number(localStorage.getItem("pos.printCopies")) || 2)); } catch { return 2; } });
  const [copiesDraft, setCopiesDraft] = useState<string | null>(null);
  // وضع تعديل الفاتورة: معرف الأمر الجاري تعديله (يُعلن مبكرًا — avail تقرأه قبل تعريف لاحق)
  const [editingOrderId, setEditingOrderId] = useState<number | null>(null);
  const [originalQty, setOriginalQty] = useState<Record<number, number>>({});
  const [originalPrice, setOriginalPrice] = useState<Record<number, number>>({});
  const [qtyDraft, setQtyDraft] = useState<Record<number, string>>({});
  const [previewOrder, setPreviewOrder] = useState<any>(null);
  const validSavedWarehouse = !warehouses.data?.length || warehouses.data.some((item) => String(item.id) === warehouse);
  const effectiveWarehouse = warehouse && (editingOrderId !== null || validSavedWarehouse)
    ? warehouse
    : String(warehouses.data?.[0]?.id ?? "");
  const banks = useFetch(() => api.get<{ id: number; name: string; is_active: boolean }[]>("/banks?limit=200"), "pos-banks");
  const [splitMode, setSplitMode] = useState(false);
  const [splitCash, setSplitCash] = useState("");
  const HELD_KEY = "pos-held-carts";
  const DRAFT_KEY = "pos-draft-cart";
  const [heldCarts, setHeldCarts] = useState<{ id: string; savedAt: string; cart: CartLine[]; customer: Party | null; notes: string }[]>(() => {
    try { return JSON.parse(localStorage.getItem(HELD_KEY) || "[]"); } catch { return []; }
  });
  const holdCart = () => {
    if (!cart.length) return;
    const entry = { id: makeHoldId(), savedAt: new Date().toISOString(), cart, customer, notes: "" };
    setHeldCarts((current) => [entry, ...current].slice(0, 10));
    setCart([]);
    setCustomer(null);
    toast(`عُلّقت الفاتورة (${entry.id}) — استرجعها من قائمة «معلّقة»`);
  };
  useEffect(() => {
    try { localStorage.setItem(HELD_KEY, JSON.stringify(heldCarts)); } catch { /* storage unavailable */ }
  }, [heldCarts]);
  const restoreHeld = (id: string) => {
    const entry = heldCarts.find((h) => h.id === id);
    if (!entry) return;
    if (cart.length && !confirm("السلة الحالية ستُستبدل بالمعلّقة. متابعة؟")) return;
    setCart(entry.cart);
    setCustomer(entry.customer);
    setHeldCarts((current) => current.filter((h) => h.id !== id));
  };
  const [discountValue, setDiscountValue] = useState("");
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const search = useAction();
  const sale = useAction();
  const dl = useAction();
  const thermal = useAction();
  const box = useRef<HTMLInputElement>(null);

  // ==== وضع الكاشير الأوفلاين: كاش منتجات + قائمة انتظار فواتير + مزامنة تلقائية ====
  const [offlineProducts, setOfflineProducts] = useState<{ at: string } | null>(null); // نستخدم الكاش عند الانقطاع
  const [pending, setPending] = useState<OfflineSale[]>(() => offlineQueue());
  const [syncMsg, setSyncMsg] = useState<string | null>(null);
  const sync = useAction();
  const doSync = (silent = false) => void sync.run(async () => {
    const r = await syncOfflineQueue();
    setPending(offlineQueue());
    setSyncMsg(r.synced === 0 && r.failed === 0 ? null
      : `${t("تمت مزامنة")}: ${num(r.synced)}${r.failed ? ` · ${t("مرفوضة")}: ${num(r.failed)}` : ""}${r.stillQueued ? ` · ${t("ما زالت معلقة")}: ${num(r.stillQueued)}` : ""}`);
    if (r.synced > 0) invoices.reload();
    if (!silent && r.stillQueued === 0 && r.failed === 0) setOfflineProducts(null);
  });
  const pendingCount = pending.filter((s) => s.order_id === undefined).length;
  // مزامنة تلقائية: عند فتح الشاشة + عند عودة الاتصال
  useEffect(() => {
    if (pendingCount > 0) void doSync(true);
    const onOnline = () => { if (pendingCount > 0) void doSync(true); };
    window.addEventListener("online", onOnline);
    return () => window.removeEventListener("online", onOnline);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ==== مسودة السلة: حفظ تلقائي لكل تغيير + استرجاع عند العودة للشاشة ====
  const [draftRestore, setDraftRestore] = useState<{ cart: CartLine[]; customer: Party | null; savedAt: string } | null>(() => {
    try {
      const raw = localStorage.getItem(DRAFT_KEY);
      if (!raw) return null;
      const d = JSON.parse(raw) as { cart: CartLine[]; customer: Party | null; savedAt: string };
      return d?.cart?.length ? d : null;
    } catch { return null; }
  });
  useEffect(() => {
    try {
      if (cart.length) {
        localStorage.setItem(DRAFT_KEY, JSON.stringify({ cart, customer, savedAt: new Date().toISOString() }));
      }
    } catch { /* storage unavailable */ }
  }, [cart, customer]);
  const clearDraft = () => {
    try { localStorage.removeItem(DRAFT_KEY); } catch { /* storage unavailable */ }
    setDraftRestore(null);
  };
  const restoreDraft = () => {
    if (!draftRestore) return;
    setCart(draftRestore.cart);
    setCustomer(draftRestore.customer);
    setDraftRestore(null);
  };

  // ==== شبكة المنتجات اللمسية: أصناف المخزن المختار — بحث فوري محلي + ترقيم ====
  // ==== نتائج البحث (قائمة تحت المربع) + دفئة كاش الأوفلاين لأصناف المخزن المختار ====
  const [hits, setHits] = useState<Product[]>([]);
  const hitsRef = useRef<HTMLUListElement | null>(null);
  const qtyRefs = useRef<Record<number, HTMLInputElement | null>>({});
  // التنقل بالأسهم داخل قائمة النتائج: الخيار المُشار إليه يُظلَّل أزرق وEnter يختاره
  const [hitIdx, setHitIdx] = useState(-1);
  // سلسلة التركيز بـEnter: العميل ← المندوب ← المخزن ← طريقة الدفع ← بحث الأصناف (طلب 2026-11-22)
  const repSelRef = useRef<HTMLSelectElement | null>(null);
  const whSelRef = useRef<HTMLSelectElement | null>(null);
  const paySelRef = useRef<HTMLSelectElement | null>(null);
  const updateHits = (next: Product[]) => {
    setHits(next);
    setHitIdx(-1);
  };
  useEffect(() => {
    if (hitIdx < 0 || !hitsRef.current) return;
    (hitsRef.current.children[hitIdx] as HTMLElement | undefined)?.scrollIntoView({ block: "nearest" });
  }, [hitIdx]);
  useEffect(() => {
    if (!effectiveWarehouse) return;
    let alive = true;
    api.get<Product[]>(`/products?is_active=true&limit=500&stock_warehouse_id=${effectiveWarehouse}`)
      .then((r) => {
        if (!alive) return;
        setOfflineProducts(null);
        cacheProducts(effectiveWarehouse, r);
      })
      .catch(() => {
        if (!alive) return;
        // أوفلاين: أصناف مخزنة محليًا من آخر جلب ناجح — كاشير يكمل البيع بأحدث معلومة متاحة
        const cached = cachedProducts<Product>(effectiveWarehouse);
        setOfflineProducts(cached ? { at: cached.cachedAt } : null);
      });
    return () => { alive = false; };
  }, [effectiveWarehouse]);

  // المخزن الافتراضي مشتق من أول مخزن متاح دون مزامنة حالة بعد العرض.

  // ==== باركود مستمر + اختصارات لوحة مفاتيح (F2 بحث · F4 حفظ · F8 تفريغ) ====
  const submitRef = useRef<() => void>(() => {});
  const resetRef = useRef<() => void>(() => {});
  const canPayRef = useRef(false);
  const scanBuf = useRef({ text: "", last: 0 });
  const addRef = useRef<(product: Product) => void>(() => {});
  const fetchProductsSearchRef = useRef<(term: string, limit: number) => Promise<Product[]>>(async () => []);
  const scanSearchRef = useRef<(code: string) => void>(() => {});
  /** What is on the shelf in the selected warehouse (the API only sends it when asked for one warehouse).
   *  في وضع تعديل الفاتورة: كميات الفاتورة المحفوظة تُحتسب ضمن المتاح لأن الحفظ يرجعها ثم يخصم الجديدة. */
  const avail = (p: Product) =>
    (p.warehouse_quantity ?? p.quantity) + (editingOrderId ? (originalQty[p.id] ?? 0) : 0);

  /** سعر الوحدة الفعلي بعد خصم السطر — كل الحسابات والإرسال عليه */
  const unitEff = (l: CartLine) => discountedUnitPrice(l.price, l.discountPct);

  const total = cart.reduce((s, l) => s + l.quantity * unitEff(l), 0);
  const totalCents = cart.reduce((s, l) => s + l.quantity * Math.round(unitEff(l) * 100), 0);
  const discountInput = discountValue === "" ? 0 : Number(discountValue);
  const discountCents = discountMode === "percent"
    ? Math.round(totalCents * discountInput / 100)
    : Math.round(discountInput * 100);
  const discountAmount = discountCents / 100;
  const netDue = Math.max(0, totalCents - discountCents) / 100;
  const netCents = Math.round(netDue * 100);
  const vatCents = taxEnabled ? Math.round(netCents * 0.14) : 0;
  const vatAmount = vatCents / 100;
  const grandDue = (netCents + vatCents) / 100;
  const validDiscount = Number.isFinite(discountInput) && discountInput >= 0 && (discountMode === "percent" ? discountInput <= 100 : discountCents <= totalCents);
  const splitCashAmount = splitMode && splitCash !== "" ? Number(splitCash) : 0;
  const splitBankAmount = splitMode ? Math.max(0, grandDue - splitCashAmount) : 0;
  const paid = splitMode
    ? splitCashAmount + splitBankAmount
    : customer && paidInput !== "" ? Number(paidInput) : grandDue;
  const change = !customer && tendered !== "" ? Number(tendered) - grandDue : null;
  const overStock = cart.filter((l) => l.quantity > avail(l.product));
  // صلاحية تعديل سعر البيع: الحقل متاح للمدير أو حامل الصلاحية، والتعديل بالزيادة فقط — ليس أقل من سعر البيع المعتمد.
  const canEditPrice = isManager || can("sales.order.price_increase");
  // حماية السعر: في وضع التعديل الحد الأدنى هو سعر الفاتورة الأصلي نفسه (المعتمد عند البيع)،
  // وفي الفاتورة الجديدة حد الأدنى سعر البيع المعتمد للصنف — الزيادة مسموحة دائمًا (طلب 2026-11-22)
  const underPriced = cart.filter((l) =>
    Number(l.price) < (editingOrderId
      ? (originalPrice[l.product.id] ?? Number(l.product.sale_price))
      : Number(l.product.sale_price)),
  );
  const validPcts = cart.every((l) => {
    const p = Number(l.discountPct ?? 0);
    return Number.isFinite(p) && p >= 0 && p <= 100;
  });
  const validLines = cart.length > 0 && validPcts && cart.every((l) => l.quantity >= 1 && Number(l.price) >= 0);
  const receivedForQuotation = quotationReceived === "" ? 0 : Number(quotationReceived);
  const validQuotationReceived = Number.isFinite(receivedForQuotation) && receivedForQuotation >= 0 && receivedForQuotation <= grandDue + 1e-9;
  const canPay = !!effectiveWarehouse && validLines && validDiscount && overStock.length === 0 && underPriced.length === 0 && (documentType === "quotation" ? validQuotationReceived : paid >= 0 && paid <= grandDue + 1e-9);
  useEffect(() => { canPayRef.current = canPay; }, [canPay]);
  const discountedItems = distributeDiscount(cart, discountCents);

  const add = (p: Product) => {
    setNotice(null);
    updateHits([]);
    setQtyDraft((d) => { const { [p.id]: _drop, ...rest } = d; return rest; });
    setCart((c) => {
      const i = c.findIndex((l) => l.product.id === p.id);
      if (i >= 0) return c.map((l, j) => (j === i ? { ...l, quantity: l.quantity + 1 } : l));
      return [...c, { product: p, quantity: 1, price: String(Number(p.sale_price)), discountPct: "0" }];
    });
    setQ("");
    // التدفق: الصنف أُضيف → التركيز يقفز لمربع الكمية مع تحديد الرقم للكتابة فوقه
    setTimeout(() => {
      const el = qtyRefs.current[p.id];
      el?.focus();
      el?.select();
    }, 0);
  };
  useEffect(() => { addRef.current = add; });

  /** بحث المنتجات مع احتياطي أوفلاين: عند انقطاع الشبكة يبحث في الكاش المحلي للمخزن.
   *  يظهر فقط ما له كمية متاحة > 0 في المخزن المحدد (min_qty — طلب 2026-11-22):
   *  الكاشير لا يستطيع بيع ما لا يوجد أصلًا، فإخفاؤه يقلّص النتائج لما يُباع فعلًا. */
  const fetchProductsSearch = async (term: string, limit: number): Promise<Product[]> => {
    try {
      const r = await api.get<Product[]>(`/products?search=${encodeURIComponent(term)}&is_active=true&limit=${limit}&min_qty=0.0001${effectiveWarehouse ? `&stock_warehouse_id=${effectiveWarehouse}` : ""}`);
      return Array.isArray(r) ? r : [];
    } catch (e) {
      if (e instanceof ApiError && e.status === 0) {
        const cached = cachedProducts<Product>(effectiveWarehouse);
        if (cached) {
          setOfflineProducts({ at: cached.cachedAt });
          const f = term.toLowerCase();
          return cached.products
            .filter((p) => (p.warehouse_quantity ?? p.quantity) > 0)
            .filter((p) => p.sku.toLowerCase().includes(f) || p.name.toLowerCase().includes(f))
            .slice(0, limit);
        }
      }
      throw e;
    }
  };
  useEffect(() => { fetchProductsSearchRef.current = fetchProductsSearch; });
  useEffect(() => {
    scanSearchRef.current = (code) => void search.run(async () => {
      const results = await fetchProductsSearchRef.current(code, 5);
      const exact = results.find((product) => product.sku.toLowerCase() === code.toLowerCase());
      if (exact) addRef.current(exact);
    });
  }, [search]);

  useEffect(() => {
    if (screen !== "new") return;
    const handler = (e: KeyboardEvent) => {
      if (e.key === "F2") {
        e.preventDefault();
        box.current?.focus();
      } else if (e.key === "F4") {
        e.preventDefault();
        if (canPayRef.current) submitRef.current();
      } else if (e.key === "F8") {
        e.preventDefault();
        setCart([]);
      } else if (e.key.length === 1 && /[a-zA-Z0-9._-]/.test(e.key)) {
        const now = Date.now();
        const buf = scanBuf.current;
        if (now - buf.last > 120) buf.text = "";
        buf.last = now;
        buf.text += e.key;
      } else if (e.key === "Enter") {
        const code = scanBuf.current.text.trim();
        scanBuf.current.text = "";
        if (code.length >= 6) scanSearchRef.current(code);
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [screen]);

  // ==== بحث لحظي أثناء الكتابة (تأخير 350ms): تظهر النتائج دون انتظار Enter —
  // لا إضافة تلقائية هنا حتى لا يُضاف صنف خطأ منتصف الكتابة؛ الإضافة عند Enter/الصوت ====
  const liveTok = useRef(0);
  useEffect(() => {
    const term = q.trim();
    if (term.length < 2) return;
    const tok = ++liveTok.current;
    const timer = setTimeout(() => {
      void (async () => {
        try {
          const r = await fetchProductsSearch(term, 1000);
          if (liveTok.current === tok) updateHits(r);
        } catch { /* الخطأ يظهر عبر useAction عند Enter */ }
      })();
    }, 350);
    return () => clearTimeout(timer);
    // fetchProductsSearch تُغلق على الحالة الحية عبر refs المذكورة في المنطق أعلاه
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, effectiveWarehouse]);

  /** بحث موحّد (باركود/كتابة/صوت): مطابقة تامة أو نتيجة وحيدة = إضافة مباشرة؛
   *  وإلا تظهر نتائج الشبكة نفسها لأن مربع البحث يُصفّيها لحظيًا. */
  const applyTerm = (term: string) => {
    const t2 = term.trim();
    if (!t2) return;
    void search.run(async () => {
      const r = await fetchProductsSearch(t2, 1000);
      const exact = r.filter((p) => p.sku.toLowerCase() === t2.toLowerCase());
      if (exact.length === 1 || r.length === 1) { add(exact[0] ?? r[0]); return; }
      updateHits(r);
      setNotice(r.length === 0 ? t("pos.noProduct") : null);
    });
  };

  // ==== البحث الصوتي: 🎤 بجانب مربع الباركود — انطق اسم الصنف فيُبحث ويُضاف تلقائيًا إن كان وحيدًا ====
  const [voiceListening, setVoiceListening] = useState(false);
  const [voiceMsg, setVoiceMsg] = useState<string | null>(null);
  const recRef = useRef<any>(null);
  const voiceSupported = !!speechRecognition();
  // مسودة الكمية الحرة: تكتب ما تشاء داخل المربع (بلا أسهم ولا تطبيع قسري)،
  // وتُحفظ القيمة في السلة لحظيًا مع كل رقم صالح، وتُمسّ المسودة عند الخروج/Enter
  // إضافة عميل جديد بسرعة من شاشة البيع: عميل غير مسجل → نافذة اسم + هاتف + مدينة/محافظة → إنشاء واختيار فوري
  const [newCustOpen, setNewCustOpen] = useState(false);
  const [newCustName, setNewCustName] = useState("");
  const [newCustPhone, setNewCustPhone] = useState("");
  const [newCustCity, setNewCustCity] = useState("");
  const [newCustGov, setNewCustGov] = useState("");
  const newCustAct = useAction();

  const reset = () => {
    clearDraft();
    setCart([]);
    setCustomer(null);
    setPaidInput("");
    setTendered("");
    setQuotationReceived("");
    setDiscountMode("amount");
    setDiscountValue("");
    setMethod("cash");
    setReceipt(null);
    setTaxEnabled(false);
    setTaxRatePct(14);
    setDocumentType("invoice");
    setSafeId("");
    setQ("");
    updateHits([]);
    setEditingOrderId(null);
    setScreen("history");
  };
  useEffect(() => { resetRef.current = reset; });

  const startVoice = () => {
    const SR = speechRecognition();
    if (!SR) return;
    setVoiceMsg(null);
    try {
      try { recRef.current?.stop?.(); } catch { /* جلسة سابقة منتهية */ }
      const rec = new SR();
      rec.lang = "ar-EG";
      rec.interimResults = true;
      rec.maxAlternatives = 1;
      rec.onresult = (e: any) => {
        let text = "";
        for (let i = e.resultIndex; i < e.results.length; i++) text += e.results[i][0].transcript;
        setQ(text.trim());
        if (!e.results[e.results.length - 1].isFinal) return;
        const term = text.trim();
        if (!term) return;
        void search.run(async () => {
          const r = await fetchProductsSearch(term, 1000);
          const exact = r.filter((p) => p.sku.toLowerCase() === term.toLowerCase());
          if (r.length === 1 || exact.length === 1) { add(exact[0] ?? r[0]); return; }
          updateHits(r);
          setNotice(r.length === 0 ? t("pos.noProduct") : null);
        });
      };
      rec.onerror = (e: any) => {
        setVoiceListening(false);
        const code = String(e?.error ?? "");
        setVoiceMsg(
          code === "not-allowed" || code === "service-not-allowed" ? t("مُنح إذن الميكروفون للموقع ثم أعد المحاولة")
          : code === "network" ? t("البحث الصوتي يحتاج اتصال إنترنت في هذا المتصفح")
          : code === "no-speech" ? null
          : t("تعذر البحث الصوتي — حاول مرة أخرى"),
        );
      };
      rec.onend = () => setVoiceListening(false);
      recRef.current = rec;
      setVoiceListening(true);
      rec.start();
    } catch {
      setVoiceListening(false);
      setVoiceMsg(t("تعذر البحث الصوتي — حاول مرة أخرى"));
    }
  };
  // إسكات الميكروفون عند مغادرة شاشة البيع
  useEffect(() => () => { try { recRef.current?.stop?.(); } catch { /* noop */ } }, []);

  const submitDocument = () => {
    const isQuotation = documentType === "quotation";
    if (isQuotation && !customer) return;
    if (editingOrderId && !customer) { setNotice(t("تعديل الفاتورة يتطلب اختيار العميل")); return; }
    void sale.run(async () => {
      const safeName = safes.data?.find((s) => String(s.id) === safeId)?.name ?? safeId;
      const repName = (reps.data ?? []).find((r) => String(r.id) === repId)?.name ?? repId;
      const metadata = [
        ...(isQuotation ? [] : [`مندوب البيع: ${repName || "بدون مندوب"}`]),
        `الخزينة: ${safeName || "—"}`,
        `طريقة الدفع: ${METHOD_LABEL[method]}`,
        ...(isQuotation ? [`المبلغ المستلم: ${receivedForQuotation}`] : []),
        ...(discountCents ? [`الخصم: ${money(discountAmount)}${discountMode === "percent" ? ` (${discountInput}%)` : ""}`] : []),
      ].join(" · ");
      const received = isQuotation ? receivedForQuotation : splitMode ? grandDue : customer ? paid : undefined;
      const splitPayments = splitMode && !isQuotation ? [
        { method: "cash" as const, amount: String(Math.min(splitCashAmount, grandDue)), safe_id: safeId === "" ? null : Number(safeId) },
        { method: "bank" as const, amount: String(splitBankAmount), bank_id: bankId === "" ? null : Number(bankId) },
      ].filter((l) => Number(l.amount) > 0) : undefined;
      const payload = {
        warehouse_id: Number(effectiveWarehouse),
        customer_id: customer?.id ?? null,
        rep_id: repId === "" ? null : Number(repId),
        items: discountedItems,
        // في وضع التعديل تُسوّى الفروق فقط؛ السداد المسجل لا يتغير (يُعدَّل من شاشة السداد)
        amount_paid: editingOrderId || received === undefined ? undefined : String(received),
        tax_rate: taxEnabled ? String(taxRatePct) : "0",
        method,
        ...(!editingOrderId && splitPayments ? { payments: splitPayments } : {}),
        notes: metadata,
      };
      if (editingOrderId) {
        // تحديث الفاتورة بنفس الرقم: الخادم يسوّي فروق المخزون والتكلفة والإيراد والضريبة ورصيد العميل
        const u = await api.post<any>(`/sales-orders/${editingOrderId}/update`, payload);
        void api.printPdf((isQuotation ? `/sales-orders/${u.id}/quotation.pdf` : `/sales-orders/${u.id}/pdf`) + `?copies=${printCopies}`);
        setEditingOrderId(null);
        resetRef.current();
        setNotice(`✅ ${t("تم تحديث الفاتورة")} SO-${editingOrderId} (${money(grandDue)}) — ${t("بنفس الرقم، وحُدّثت البنود والمخزون والقيود ورصيد العميل")}`);
        invoices.reload();
        // فتح المعاينة فورًا بالبيانات المحدَّثة من الخادم لإظهار التعديلات
        try { setPreviewOrder(await api.get<any>(`/sales-orders/${u.id}`)); } catch { /* المعاينة اختيارية */ }
        return;
      }
      let r: Receipt;
      try {
        r = await api.post<Receipt>("/pos/checkout", payload);
      } catch (e) {
        // وضع الكاشير الأوفلاين: انقطاع الشبكة فقط (أخطاء الخادم الحقيقية لا تُؤجَّل)
        if (e instanceof ApiError && e.status === 0) {
          const queued = queueOfflineSale(payload,
            `${customer?.name ?? t("عميل نقدي")} · ${money(grandDue)} · ${cart.length} ${t("بند")}`);
          clearDraft();
          setCart([]);
          setCustomer(null);
          setPaidInput("");
          setTendered("");
          setPending(offlineQueue());
          setNotice(`📴 ${t("انقطع الاتصال — حُفظت الفاتورة في قائمة الانتظار وستُرسل تلقائيًا عند عودة الاتصال")} (${queued.id})`);
          void doSync(true);
          return;
        }
        throw e;
      }
      // الطباعة مباشرة من وثيقة PDF الرسمية بعدد النسخ المختار (قوالب المستندات + شعار العميل) — بلا نافذة «تم البيع»
      void api.printPdf((isQuotation ? `/sales-orders/${r.order_id}/quotation.pdf` : `/sales-orders/${r.order_id}/pdf`) + `?copies=${printCopies}`);
      reset();
      setScreen("new");
      setTimeout(() => { (document.querySelector('input[placeholder*="ابحث عن العميل"]') as HTMLElement | null)?.focus(); }, 0);
      setNotice(`✅ ${t("تم حفظ الفاتورة")} SO-${r.order_id} (${money(grandDue)}) — ${t("وفُتحت نافذة الطباعة")}`);
      invoices.reload();
    });
  };
  useEffect(() => { submitRef.current = submitDocument; });

  const startNewInvoice = () => {
    reset();
    setScreen("new");
  };

  // ==== معاينة/تعديل/حذف فاتورة محفوظة: تعديل وحذف = مرتجع كامل آلي ثم تحميل البنود في السلة (طلب 2026-11-22) ====
  const [editConfirm, setEditConfirm] = useState<Order | null>(null);
  const [deleteConfirm, setDeleteConfirm] = useState<Order | null>(null);
  const previewAct = useAction();
  const editAct = useAction();
  const delAct = useAction();

  /** تحميل بنود فاتورة في السلة للتعديل بنفس الرقم: الأصناف من قائمة المخزن عند ورودها،
   *  ومن بند الفاتورة نفسه لمن هو خارج الصفحة الأولى (limit=1000 من 13k صنف) — طلب 2026-11-22 */
  const loadOrderIntoCart = async (order: any): Promise<string[]> => {
    const products = await api.get<Product[]>(`/products?is_active=true&limit=1000&stock_warehouse_id=${order.warehouse_id}`);
    const byId = new Map<number, Product>(products.map((p) => [p.id, p]));
    const lines: CartLine[] = [];
    const orig: Record<number, number> = {};
    const origPrice: Record<number, number> = {};
    for (const it of order.items ?? []) {
      // صفوف الكمية صفر محفوظة فقط لأنها مرتبطة بمرتجعات تاريخية؛ لا تُحمَّل كسطر قابل للبيع.
      const qty = Number(it.quantity);
      if (!Number.isFinite(qty) || qty <= 0) continue;
      const price = String(Number(it.unit_price));
      orig[it.product_id] = (orig[it.product_id] ?? 0) + qty;
      origPrice[it.product_id] = Math.min(origPrice[it.product_id] ?? Number(it.unit_price), Number(it.unit_price));
      const p = byId.get(it.product_id);
      if (p) {
        lines.push({ product: p, quantity: qty, price, discountPct: "0" });
      } else {
        // الصنف خارج صفحة قائمة المخزن (مبيعًا/غير نشط) — سطر مبني من بند الفاتورة نفسه،
        // والخادم يتحقق من توفره عند التحديث ويرفض 409 إن لم يكفِ
        lines.push({
          product: {
            id: it.product_id,
            sku: "",
            name: it.product_name || `#${it.product_id}`,
            description: null,
            unit: "",
            cost_price: "0",
            sale_price: String(Number(it.unit_price)),
            quantity: 0,
            reorder_level: 0,
            is_active: true,
            warehouse_id: order.warehouse_id,
          } as Product,
          quantity: qty,
          price,
          discountPct: "0",
        });
      }
    }
    setOriginalQty(orig);
    setOriginalPrice(origPrice);
    // استعادة حالة الفاتورة الأصلية حتى لا يغيّر الحفظ الضريبة/الخصم/الخزينة بصمت
    const rate = Number(order.tax_rate) || 0;
    setTaxRatePct(rate > 0 ? rate : 14);
    setTaxEnabled(rate > 0);
    setDiscountMode("amount");
    setDiscountValue(Number(order.discount_amount) > 0 ? String(Number(order.discount_amount)) : "");
    setSafeId(order.safe_id ? String(order.safe_id) : "");
    setSplitMode(false);
    setPaidInput("");
    setTendered("");
    setQuotationReceived("");
    setWarehouse(String(order.warehouse_id));
    setDocumentType("invoice");
    setRepId(order.rep_id ? String(order.rep_id) : "");
    setCustomer(null);
    setCart(lines);
    setScreen("new");
    try {
      const cust = await api.get<Party>(`/customers/${order.customer_id}`);
      setCustomer(cust);
    } catch { /* العميل اختياري في المتابعة */ }
    return [];
  };

  const invoiceFile = (order: Order) => {
    return (
      <tr key={order.id}>
        <td dir="ltr">SO-{order.id}</td>
        <td>{dateTime(order.created_at)}</td>
        <td>{order.party_name || "—"}</td>
        <td>{warehouses.data?.find((item) => item.id === order.warehouse_id)?.name || `#${order.warehouse_id}`}</td>
        <td>{order.created_by_name || "—"}</td>
        <td className="num">{money(order.total_amount)}</td>
        <td><PaymentBadge status={order.payment_status} /></td>
        <td className="actions">
          <button className="btn-view" disabled={previewAct.busy} title={t("معاينة الفاتورة")} onClick={() => void previewAct.run(async () => { const full = await api.get<any>(`/sales-orders/${order.id}`); setPreviewOrder(full); })}></button>
          {isManager && (
            <>
              <button className="btn-edit" disabled={editAct.busy} title={t("تعديل الفاتورة بنفس الرقم — تسوية فروق المخزون والقيود ورصيد العميل")} onClick={() => setEditConfirm(order)}></button>
              <button className="btn-delete" disabled={delAct.busy} title={t("إلغاء الفاتورة — مرتجع كامل يعكس المخزون والقيود")} onClick={() => setDeleteConfirm(order)}></button>
            </>
          )}
          <button className="btn btn-sm" onClick={() => void dl.run(() => api.download(`/sales-orders/${order.id}/pdf`, `invoice-SO-${order.id}.pdf`))}>PDF</button>
          <button className="btn btn-sm" onClick={() => void dl.run(() => api.download(`/sales-orders/${order.id}/receipt`, `receipt-SO-${order.id}.pdf`))}>{t("إيصال")}</button>
        </td>
      </tr>
    );
  };

  return (
    <>
      {screen === "history" ? (
        <PageHeader title={t("فواتير البيع")}>
          {invoices.data && invoices.data.length > 0 && (
            <button className="btn-print pill-lg" onClick={() => {
              const f = document.createElement("iframe"); f.style.cssText = "position:fixed;right:0;bottom:0;border:0;width:0;height:0;"; document.body.appendChild(f); const w = f.contentWindow;
              if (!w) return;
              const printRows = invoices.data ?? [];
              const listTitle = t("بيان فواتير البيع");
              const rowsHtml = printRows.map((o) => `
                <tr>
                  <td>${esc(`SO-${o.id}`)}</td>
                  <td>${esc(dateTime(o.created_at))}</td>
                  <td>${esc(o.party_name || "—")}</td>
                  <td>${esc(warehouses.data?.find((item) => item.id === o.warehouse_id)?.name || `#${o.warehouse_id}`)}</td>
                  <td>${esc(o.created_by_name || "—")}</td>
                  <td>${esc(money(o.total_amount))}</td>
                  <td>${o.payment_status ? esc(PAYMENT_TEXT[o.payment_status] || o.payment_status) : "—"}</td>
                </tr>`).join("");
              const totalSum = printRows.reduce((s, o) => s + Number(o.total_amount), 0);
              w.document.write(`<!doctype html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>${esc(listTitle)}</title>
                <style>
                  body { font-family: Tahoma, Arial, sans-serif; padding: 16px; }
                  h1 { text-align: center; }
                  .muted { color: #666; text-align: center; }
                  table { width: 100%; border-collapse: collapse; }
                  th, td { border: 1px solid #999; padding: 6px 8px; text-align: center; }
                  th { background: #eee; }
                  .total { text-align: center; font-weight: bold; margin-top: 12px; }
                </style></head><body>
                <h1>${esc(listTitle)}</h1>
                <p class="muted">${esc(t("عدد الفواتير: "))}${printRows.length} · ${esc(dateTime(new Date().toISOString()))}</p>
                <table>
                  <thead><tr><th>${t("رقم الفاتورة")}</th><th>${t("التاريخ")}</th><th>${t("العميل")}</th><th>${t("المخزن")}</th><th>${t("الكاشير")}</th><th>${t("الإجمالي")}</th><th>${t("السداد")}</th></tr></thead>
                  <tbody>${rowsHtml}</tbody>
                </table>
                <p class="total">${t("الإجمالي: ")}${money(totalSum)}</p>
                </body></html>`);
              w.document.close(); w.focus(); setTimeout(() => { try { w.print(); } catch { /* ignore */ } }, 400); w.addEventListener("afterprint", () => setTimeout(() => f.remove(), 500)); setTimeout(() => f.remove(), 120000);
            }}>
              {t("طباعة")}
            </button>
          )}
          <button className="btn btn-primary btn-page-primary" onClick={startNewInvoice}>{t("+ إضافة فاتورة بيع جديدة")}</button>
        </PageHeader>
      ) : (
        <div className="pos-new-actions">
          <button className="btn" onClick={() => { reset(); setScreen("history"); }}>{t("العودة إلى الفواتير")}</button>
        </div>
      )}

      {screen === "history" && (
        <div className="orders-toolbar transaction-search-toolbar">
          <label className="orders-search transaction-search">
            <span aria-hidden="true">⌕</span>
            <input
              type="search"
              placeholder={t("ابحث في فواتير البيع والعميل…")}
              value={invSearch}
              onChange={(e) => setInvSearch(e.target.value)}
            />
          </label>
          <span className="orders-toolbar-count">
            {t("الإجمالي")}
            <b>{invoices.total}</b>
          </span>
        </div>
      )}

      <Alert>{search.error || sale.error || warehouses.error || safes.error || (screen === "history" ? invoices.error : null) || dl.error}</Alert>

      {/* ==== بانر مسودة السلة: سلة غير مكتملة من جلسة سابقة ==== */}
      {screen === "new" && draftRestore && cart.length === 0 && (
        <div className="card card-pad" style={{ marginBottom: 12, borderColor: "var(--info, #2563eb)", borderWidth: 1, display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
          <span>🛒 <b>{t("لديك مسودة سلة غير مكتملة")}</b> — {draftRestore.cart.length} {t("بند")} · {draftRestore.customer?.name ?? t("عميل نقدي")} · {t("حُفظت")}: {dateTime(draftRestore.savedAt)}</span>
          <button className="btn btn-primary btn-sm" onClick={restoreDraft}>↩ {t("استرجاع المسودة")}</button>
          <button className="btn btn-sm" onClick={clearDraft}>{t("تجاهل")}</button>
        </div>
      )}

      {/* ==== شريط وضع الكاشير الأوفلاين: بيانات محلية + فواتير معلقة + مزامنة ==== */}
      {(offlineProducts || pendingCount > 0 || sync.error || syncMsg) && (
        <div className="card card-pad" style={{ marginBottom: 12, borderColor: "var(--warn, #d97706)", borderWidth: 1 }}>
          {offlineProducts && (
            <Alert kind="info">📴 {t("أوفلاين: تُعرض أصناف مخزنة محليًا من")} {dateTime(offlineProducts.at)} — {t("البيع يُسجل تلقائيًا عند عودة الاتصال")}</Alert>
          )}
          {syncMsg && <Alert kind="info">🔄 {syncMsg}</Alert>}
          {sync.error && <Alert>⚠️ {t("تعذر بدء المزامنة")}: {sync.error}</Alert>}
          {pendingCount > 0 && (
            <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
              <b>⏳ {t("فواتير بانتظار المزامنة")}: {num(pendingCount)}</b>
              <button className="btn btn-primary btn-sm" disabled={sync.busy} onClick={() => void doSync()}>🔄 {t("مزامنة الآن")}</button>
            </div>
          )}
          {pending.length > 0 && (
            <div className="table-wrap" style={{ marginTop: 8 }}>
              <table>
                <thead><tr><th>{t("المرجع")}</th><th>{t("التاريخ")}</th><th>{t("الفاتورة")}</th><th>{t("الحالة")}</th><th></th></tr></thead>
                <tbody>
                  {pending.slice().reverse().map((s) => (
                    <tr key={s.id}>
                      <td dir="ltr">{s.id}</td>
                      <td>{dateTime(s.queuedAt)}</td>
                      <td>{s.summary}</td>
                      <td>
                        {s.order_id ? <>✅ {t("متزامنة")} — SO-{s.order_id}</>
                          : s.error ? <span style={{ color: "var(--danger, #b91c1c)" }}>⚠️ {s.error}</span>
                          : `⏳ ${t("بانتظار الاتصال")}`}
                      </td>
                      <td className="actions">
                        {!s.order_id && s.error && (
                          <>
                            <button className="btn btn-sm" disabled={sync.busy} onClick={() => void doSync()}>🔄</button>{" "}
                            <button className="btn-delete" onClick={() => {
                              if (!confirm(t("حذف الفاتورة المعلقة نهائيًا؟ لن تُسجل في النظام."))) return;
                              discardOfflineSale(s.id);
                              setPending(offlineQueue());
                            }}></button>
                          </>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
      {screen === "history" ? (
        <>
          <div className="card table-wrap">
            {invoices.loading ? <Loading /> : invoices.data?.length ? (
              <table>
                <thead><tr><th>{t("رقم الفاتورة")}</th><th>{t("التاريخ")}</th><th>{t("العميل")}</th><th>{t("المخزن")}</th><th>{t("الكاشير")}</th><th className="num">{t("الإجمالي")}</th><th>{t("السداد")}</th><th>{t("المستندات")}</th></tr></thead>
                <tbody>{invoices.data.map(invoiceFile)}</tbody>
              </table>
            ) : <Empty>{invSearch.trim() ? t("لا نتائج مطابقة") : t("لا توجد فواتير بيع سابقة.")}</Empty>}
            <Pager list={invoices} />
          </div>
          {dl.error && <Alert>{dl.error}</Alert>}
        </>
      ) : (
      <>
      {notice && <Alert kind="info">{notice}</Alert>}

      <section className="quotation-editor" aria-label={documentType === "quotation" ? t("بيانات بيان الأسعار") : t("بيانات الفاتورة")}>
        <header className="quotation-editor-head">
          <h2>{documentType === "quotation" ? t("بيان أسعار جديد") : t("فاتورة بيع جديدة")}</h2>
          <div>{t("رقم البيان: ")}<strong>{receipt ? `SO-${receipt.order_id}` : t("يُولَّد عند الحفظ")}</strong></div>
          <div>{t("التاريخ: ")}<strong>{receipt?.created_at ? dateTime(receipt.created_at) : dateTime(new Date().toISOString())}</strong></div>
        </header>
        <div className="page-actions" role="group" aria-label={t("نوع البيان")} style={{ justifyContent: "center", marginBottom: 14 }}>
          <button type="button" className={`btn ${documentType === "quotation" ? "btn-primary" : ""}`} aria-pressed={documentType === "quotation"} onClick={() => setDocumentType("quotation")}>{t("بيان أسعار")}</button>
          <button type="button" className={`btn ${documentType === "invoice" ? "btn-primary" : ""}`} aria-pressed={documentType === "invoice"} onClick={() => setDocumentType("invoice")}>{t("فاتورة")}</button>
          {editingOrderId && (
            <span className="badge" style={{ background: "#fff4d6", color: "#9a6700", fontSize: 12, fontWeight: 700 }}>
              ✏️ {t("وضع تعديل الفاتورة")} SO-{editingOrderId} — {t("الحفظ يحدّثها بنفس الرقم")}
            </span>
          )}
        </div>
        <div className={`quotation-editor-meta pos-document-meta pos-document-meta-${documentType}`}>
          <div className="quotation-meta-column pos-document-customer-column">
            <Field label={t("اسم العميل")}>
              <Lookup<Party> path="/customers" params={{ is_active: true }} value={customer} onChange={(c) => { setCustomer(c); setPaidInput(""); }} label={(p) => p.name} placeholder={t("ابحث عن العميل…")} autoFocus onPicked={() => repSelRef.current?.focus()} />
            </Field>
            <button
              type="button"
              className="btn btn-sm"
              style={{ alignSelf: "flex-start", marginTop: -4 }}
              title={t("العميل غير مسجل؟ أضفه من هنا")}
              onClick={() => { setNewCustName(""); setNewCustPhone(""); setNewCustOpen(true); }}
            >
              + {t("عميل جديد")}
            </button>
            {newCustOpen && (
              <Modal title={t("إضافة عميل جديد")} onClose={() => setNewCustOpen(false)}>
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (!newCustName.trim() || newCustAct.busy) return;
                    void newCustAct.run(async () => {
                      const created = await api.post<Party>("/customers", {
                        name: newCustName.trim(),
                        phone: newCustPhone.trim() || undefined,
                        city: newCustCity.trim() || undefined,
                        governorate: newCustGov.trim() || undefined,
                      });
                      setCustomer(created);
                      setPaidInput("");
                      setNewCustOpen(false);
                      box.current?.focus();
                    });
                  }}
                >
                  <Field label={t("اسم العميل")}>
                    <input autoFocus value={newCustName} onChange={(e) => setNewCustName(e.target.value)} placeholder={t("الاسم الكامل")} />
                  </Field>
                  <Field label={t("رقم الهاتف")}>
                    <input dir="ltr" value={newCustPhone} onChange={(e) => setNewCustPhone(e.target.value)} placeholder={t("اختياري")} />
                  </Field>
                  <Field label={t("المدينة")}>
                    <input value={newCustCity} onChange={(e) => setNewCustCity(e.target.value)} placeholder={t("اختياري")} />
                  </Field>
                  <Field label={t("المحافظة")}>
                    <input value={newCustGov} onChange={(e) => setNewCustGov(e.target.value)} placeholder={t("اختياري")} />
                  </Field>
                  {newCustAct.error && <Alert>{newCustAct.error}</Alert>}
                  <div className="form-actions" style={{ marginTop: 12 }}>
                    <button type="submit" className="btn btn-primary" disabled={!newCustName.trim() || newCustAct.busy}>
                      {newCustAct.busy ? t("جارٍ الإضافة…") : t("إضافة واختيار")}
                    </button>
                    <button type="button" className="btn" onClick={() => setNewCustOpen(false)}>{t("إلغاء")}</button>
                  </div>
                </form>
              </Modal>
            )}
            <Field label={t("رقم الهاتف")}>
              <a className={`btn customer-phone-button customer-phone-${documentType}`} href={customer?.phone ? `tel:${customer.phone}` : undefined} aria-label={`${t("رقم هاتف العميل في ")}${documentType === "quotation" ? t("بيان الأسعار") : t("الفاتورة")}`} aria-disabled={!customer?.phone} onClick={(event) => { if (!customer?.phone) event.preventDefault(); }}>
                {customer?.phone || t("اختر العميل لعرض رقم الهاتف")}
              </a>
            </Field>
            <Field label={t("اسم المخزن")}>
              <select ref={whSelRef} value={effectiveWarehouse} aria-label={t("اسم المخزن")} onChange={(e) => {
                setWarehouse(e.target.value);
                setCart([]);
                setQ("");
                updateHits([]);
                try { localStorage.setItem(WAREHOUSE_KEY, e.target.value); } catch { /* storage unavailable */ }
              }} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); paySelRef.current?.focus(); } }}>
                <option value="">{t("— اختر المخزن —")}</option>
                {warehouses.data?.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
              </select>
            </Field>
          </div>
          <div className="quotation-meta-column">
            <Field label={t("مندوب المبيعات")}>
              <select ref={repSelRef} aria-label={t("مندوب المبيعات")} value={repId} onChange={(e) => setRepId(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); whSelRef.current?.focus(); } }}>
                <option value="">{t("— بدون مندوب —")}</option>
                {(reps.data ?? []).filter((r) => r.is_active).map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
              </select>
            </Field>
            <Field label={t("اسم الخزينة")}>
              <select aria-label={t("اسم الخزينة")} value={safeId} onChange={(e) => setSafeId(e.target.value)}>
                <option value="">{t("— اختر الخزينة —")}</option>
                {(safes.data ?? []).filter((s) => s.is_active).map((safe) => <option key={safe.id} value={safe.id}>{safe.name}</option>)}
              </select>
            </Field>
            <Field label={t("pos.paymentMethod")}>
              <select ref={paySelRef} aria-label={t("pos.paymentMethod")} value={method} onChange={(e) => setMethod(e.target.value as PaymentMethod)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); box.current?.focus(); } }}>
                {(Object.keys(METHOD_LABEL) as PaymentMethod[]).map((m: PaymentMethod) => <option key={m} value={m}>{methodLabel(m)}</option>)}
              </select>
            </Field>
          </div>
        </div>
      </section>

      <div className="pos-sale-layout">
        <div className="card card-pad pos-items-card">
          <form className="page-actions" style={{ marginBottom: 8 }} onSubmit={(e) => { e.preventDefault(); applyTerm(q); }}>
            <input
              ref={box}
              style={{ flex: 1, minWidth: 380 }}
              placeholder={t("امسح الباركود أو اكتب/انطق اسم الصنف — ⬆⬇ للتنقل وEnter للاختيار")}
              aria-label={t("بحث عن منتج")}
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                if (e.target.value.trim().length < 2) updateHits([]);
              }}
              onKeyDown={(e) => {
                if (hits.length === 0) return;
                if (e.key === "ArrowDown") { e.preventDefault(); setHitIdx((i) => Math.min(hits.length - 1, i + 1)); }
                else if (e.key === "ArrowUp") { e.preventDefault(); setHitIdx((i) => Math.max(0, i - 1)); }
                else if (e.key === "Enter") {
                  e.preventDefault();
                  const pointed = hitIdx >= 0 ? hits[hitIdx] : undefined;
                  if (pointed) add(pointed);
                  else applyTerm(q);
                }
                else if (e.key === "Escape") { setQ(""); updateHits([]); }
              }}
            />
            <button
              type="button"
              className="btn"
              title={voiceSupported ? t("بحث صوتي — اضغط ثم انطق اسم الصنف") : t("البحث الصوتي غير مدعوم في هذا المتصفح — استخدم Chrome أو Edge")}
              aria-label={t("بحث صوتي")}
              disabled={!voiceSupported || voiceListening || search.busy}
              style={voiceListening ? { borderColor: "#b42318", color: "#b42318" } : undefined}
              onClick={startVoice}
            >
              {voiceListening ? "🎙️" : "🎤"}
            </button>
          </form>
          {(voiceMsg || voiceListening) && (
            <p className="muted" style={{ fontSize: 12, margin: "-4px 0 8px" }}>
              {voiceListening ? t("🎙️ أسمعك… انطق اسم الصنف") : voiceMsg}
            </p>
          )}
          {hits.length > 0 && (
            <ul ref={hitsRef} style={{ listStyle: "none", margin: "0 0 10px", padding: 0, maxHeight: "45vh", overflowY: "auto" }}>
              {hits.map((p, i) => (
                <li key={p.id}>
                  <button
                    type="button"
                    className="btn"
                    style={{
                      width: "100%", textAlign: "start", marginBottom: 4,
                      ...(i === hitIdx ? { background: "#eff6ff", color: "#1d4ed8", borderColor: "#93c5fd", fontWeight: 600 } : {}),
                    }}
                    aria-selected={i === hitIdx}
                    onClick={() => add(p)}
                    onMouseEnter={() => setHitIdx(i)}
                  >
                    {p.name} ({p.sku}) — {money(p.sale_price)} — {t("المتاح ")}{num(avail(p))}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {cart.length === 0 ? null : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>{t("المنتج")}</th>
                    <th style={{ width: 80 }}>{t("الوحدة")}</th>
                    <th style={{ width: 90 }}>{t("الكمية")}</th>
                    <th style={{ width: 110 }}>{t("السعر")}</th>
                    <th style={{ width: 72 }} title={t("خصم السطر بنسبة مئوية — يُرسل السعر الفعلي للفاتورة")}>{t("خصم %")}</th>
                    <th className="num">{t("الإجمالي")}</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {cart.map((l) => {
                    const eff = unitEff(l);
                    const pct = Number(l.discountPct ?? 0) || 0;
                    return (
                    <tr key={l.product.id}>
                      <td>
                        {l.product.name}
                        {l.quantity > avail(l.product) && (
                          <span className="low" style={{ display: "block", fontSize: 12 }}>
                            {t("المتاح ")}{num(avail(l.product))}{t(" فقط")}
                          </span>
                        )}
                      </td>
                      <td className="muted">{l.product.unit || "—"}</td>
                      <td>
                        <input
                          ref={(el) => { qtyRefs.current[l.product.id] = el; }}
                          type="text"
                          inputMode="numeric"
                          aria-label={`${t("كمية ")}${l.product.name}`}
                          value={qtyDraft[l.product.id] ?? String(l.quantity)}
                          onChange={(e) => {
                            // الأرقام من كل اللغات تُطبَّع (هندي/فارسي/لاتيني) ثم تُحذف غير الرقمية؛
                            // الأرقام من كل اللغات تُطبَّع؛ التعديل يقبل كسورًا بشرط ألا تقل الكمية عن 1.
                            let raw = normalizeDigits(e.target.value);
                            if (editingOrderId) {
                              const parts = raw.split(".");
                              raw = (parts.length > 2 ? parts[0] + "." + parts.slice(1).join("") : raw).replace(/[^\d.]/g, "");
                            } else {
                              raw = raw.replace(/[^\d]/g, "");
                            }
                            setQtyDraft((d) => ({ ...d, [l.product.id]: raw }));
                            const n = editingOrderId
                              ? Math.max(0, Number(raw) || 0)
                              : Math.max(0, Math.floor(Number(raw) || 0));
                            setCart((c) => c.map((x) => (x === l ? { ...x, quantity: n } : x)));
                          }}
                          onBlur={() => setQtyDraft((d) => { const { [l.product.id]: _drop, ...rest } = d; return rest; })}
                          onKeyDown={(e) => { if (e.key === "Enter") { (e.target as HTMLInputElement).blur(); box.current?.focus(); } }}
                        />
                      </td>
                      <td>
                        <input
                          type="text"
                          inputMode="decimal"
                          aria-label={`${t("سعر ")}${l.product.name}`}
                          value={l.price}
                          readOnly={!canEditPrice}
                          title={canEditPrice ? t("تعديل سعر البيع بالزيادة فقط") : t("السعر يحدده المدير فقط")}
                          onChange={(e) => setCart((c) => c.map((x) => (x === l ? { ...x, price: normalizeDigits(e.target.value).replace(/[^\d.]/g, "") } : x)))}
                        />
                        {Number(l.price) < Number(l.product.sale_price) && (
                          <span className="low" style={{ display: "block", fontSize: 12 }}>
                            {t("تعديل سعر البيع بالزيادة فقط")}
                          </span>
                        )}
                      </td>
                      <td>
                        <input
                          type="text"
                          inputMode="numeric"
                          style={{ width: 60 }}
                          aria-label={`${t("خصم ")}${l.product.name}`}
                          value={l.discountPct ?? "0"}
                          onChange={(e) => setCart((c) => c.map((x) => (x === l ? { ...x, discountPct: normalizeDigits(e.target.value).replace(/[^\d]/g, "") } : x)))}
                        />
                        {pct > 0 && (
                          <span className="muted" style={{ display: "block", fontSize: 11 }}>
                            {t("بعد الخصم: ")}{money(eff)}
                          </span>
                        )}
                      </td>
                      <td className="num" style={pct > 0 ? { fontWeight: 700 } : undefined}>{money(l.quantity * eff)}</td>
                      <td>
                        <button type="button" className="icon-btn" aria-label={`delete ${l.product.name}`} onClick={() => setCart((c) => c.filter((x) => x !== l))}>
                          ✕
                        </button>
                      </td>
                    </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>

      </div>

      <section className={`card card-pad pos-summary-card pos-summary-${documentType}`} aria-label={documentType === "quotation" ? t("إجمالي وخصم بيان الأسعار") : t("إجمالي وخصم الفاتورة")}>
        <div className="pos-summary-values">
          <div className="pos-summary-total">
            <span className="label">{t("الإجمالي المستحق")}</span>
            <strong>{money(total)}</strong>
          </div>
          <div className="pos-summary-total">
            <span className="label">{t("الإجمالي بعد الخصم")}</span>
            <strong>{money(netDue)}</strong>
          </div>
          <div className="pos-summary-total">
            <span className="label">{t("ضريبة القيمة المضافة (14%)")}</span>
            <strong>{money(vatAmount)}</strong>
          </div>
          <div className="pos-summary-total pos-summary-net">
            <span className="label">{t("الإجمالي المستحق شامل الضريبة")}</span>
            <strong>{money(grandDue)}</strong>
          </div>
        </div>
        <div className="pos-summary-fields">
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            <button type="button" className="btn btn-sm" onClick={holdCart} disabled={!cart.length}>⏸️ تعليق</button>
            {heldCarts.length > 0 && heldCarts.map((h) => (
              <button key={h.id} type="button" className="btn btn-sm btn-primary" onClick={() => restoreHeld(h.id)}
                title={`${h.customer?.name || "بدون عميل"} · ${new Date(h.savedAt).toLocaleTimeString()} · ${h.cart.length} صنف`}>
                ↩️ استرجاع {h.id}
              </button>
            ))}
          </div>
          <Field label={t("ضريبة القيمة المضافة")}>
            <select aria-label={t("تطبيق ضريبة القيمة المضافة")} value={taxEnabled ? "with-tax" : "without-tax"} onChange={(e) => setTaxEnabled(e.target.value === "with-tax")}>
              <option value="with-tax">{t("بالضريبة (14%)")}</option>
              <option value="without-tax">{t("بدون ضريبة")}</option>
            </select>
          </Field>
          <Field label={t("الدفع")} hint={t("مقسّم: نقدًا جزء والباقي من البنك في نفس الفاتورة")}>
            <select value={splitMode ? "split" : "single"} onChange={(e) => setSplitMode(e.target.value === "split")}>
              <option value="single">{t("وسيلة واحدة")}</option>
              <option value="split">{t("مقسّم (نقدًا + بنك)")}</option>
            </select>
          </Field>
          {splitMode && (
            <>
              <Field label={t("النقدي المستلم")} hint={`${t("البنك يستلم: ")}${money(splitBankAmount)}`}>
                <input dir="ltr" type="text" inputMode="decimal" value={splitCash} placeholder="0.00" onChange={(e) => setSplitCash(normalizeDigits(e.target.value).replace(/[^\d.]/g, ""))} aria-label={t("نقدي")} />
              </Field>
              <Field label={t("بنك الجزء الثاني")}>
                <select value={bankId} onChange={(e) => setBankId(e.target.value)}>
                  <option value="">—</option>
                  {(banks.data ?? []).map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
                </select>
              </Field>
            </>
          )}
          <Field label={t("الخصم")}>
            <div className="pos-discount-inputs">
              <select aria-label={t("نوع الخصم")} value={discountMode} onChange={(e) => setDiscountMode(e.target.value as DiscountMode)}>
                <option value="amount">{t("مبلغ")}</option>
                <option value="percent">{t("نسبة مئوية")}</option>
              </select>
              <input dir="ltr" type="text" inputMode="decimal" value={discountValue} onChange={(e) => setDiscountValue(normalizeDigits(e.target.value).replace(/[^\d.]/g, ""))} aria-label={discountMode === "percent" ? t("نسبة الخصم المئوية") : t("مبلغ الخصم")} placeholder={discountMode === "percent" ? "0%" : "0.00"} />
            </div>
            {discountCents > 0 && <span className="field-hint">{t("قيمة الخصم: ")}{money(discountAmount)}</span>}
            {!validDiscount && <span className="field-hint low">{t("الخصم لا يمكن أن يتجاوز الإجمالي")}{discountMode === "percent" ? t(" أو 100%") : ""}{t(".")}</span>}
          </Field>
          {documentType === "quotation" ? <Field label={t("المبلغ المستلم من العميل")} hint={t("سيُسجّل ضمن عملية البيع عند الحفظ")}>
            <input dir="ltr" type="text" inputMode="decimal" value={quotationReceived} onChange={(e) => setQuotationReceived(normalizeDigits(e.target.value).replace(/[^\d.]/g, ""))} aria-label={t("المبلغ المستلم من العميل")} />
          </Field> : <Field label={customer ? t("pos.amountPaid") : t("pos.amountReceived")} hint={editingOrderId ? t("التعديل لا يغيّر السداد المسجل — يُعدَّل من شاشة السداد") : customer ? `${t("pos.balanceDue")}: ${money(Math.max(grandDue - paid, 0))}` : change !== null ? (change >= 0 ? `${t("pos.change")}: ${money(change)}` : `${t("pos.short")} ${money(-change)}`) : t("اختياري، لحساب الباقي")}>
            <input dir="ltr" type="text" inputMode="decimal" disabled={!!editingOrderId} value={customer ? paidInput : tendered} placeholder={customer ? String(grandDue) : undefined} onChange={(e) => { const v = normalizeDigits(e.target.value).replace(/[^\d.]/g, ""); if (customer) setPaidInput(v); else setTendered(v); }} aria-label={customer ? t("pos.amountPaid") : t("pos.amountReceived")} />
          </Field>}
        </div>
        <div className={`pos-summary-actions pos-summary-actions-${documentType}`}>
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span className="muted" style={{ fontSize: 12 }}>{t("النسخ")}</span>
            <input
              dir="ltr"
              type="text"
              inputMode="numeric"
              aria-label={t("عدد نسخ الطباعة")}
              title={t("عدد نسخ طباعة الفاتورة (1-10) — كل نسخة في صفحة مستقلة")}
              style={{ width: 52, textAlign: "center" }}
              value={copiesDraft ?? String(printCopies)}
              onChange={(e) => {
                const raw = normalizeDigits(e.target.value).replace(/[^\d]/g, "");
                setCopiesDraft(raw);
                const n = Math.min(10, Math.max(1, Math.floor(Number(raw) || 1)));
                setPrintCopies(n);
                try { localStorage.setItem("pos.printCopies", String(n)); } catch { /* storage unavailable */ }
              }}
              onBlur={() => setCopiesDraft(null)}
            />
          </div>
          <button className="btn btn-primary pos-summary-primary" disabled={!canPay || (documentType === "quotation" && (!customer || !safeId)) || sale.busy || (documentType === "invoice" && change !== null && change < 0)} onClick={submitDocument}>
            {sale.busy ? t("جارٍ الحفظ…") : documentType === "quotation" ? t("حفظ وطباعة بيان الأسعار") : t("حفظ وطباعة الفاتورة")}
          </button>
          {cart.length > 0 && <button className="btn" onClick={reset}>{t("pos.cancel")}</button>}
        </div>
      </section>
      </>
      )}

      {receipt && (
        <Modal title={`${receipt.document_type === "quotation" ? t("بيان أسعار") : t("pos.receiptTitle")} SO-${receipt.order_id}`} onClose={reset}>
          <Alert>{dl.error}</Alert>
          {receipt.document_type === "quotation" && <p className="muted">{t("تم اعتماد بيان الأسعار كعملية بيع وتحديث المخزون وتسجيل المبلغ المستلم.")}</p>}
          <p>
            {t("pos.customerLabel")}: <b>{receipt.customer_name}</b>
            <br />
            {t("pos.total")}: <b>{money(receipt.total)}</b>
            {Number(receipt.discount_amount) > 0 && <>{t(" · الخصم: ")}<b>{money(receipt.discount_amount)}</b></>}
            {receipt.document_type === "invoice" ? <> · {t("pos.paid")}: <b>{money(receipt.paid)}</b></> : <>{t(" · المبلغ المستلم: ")}<b>{money(receipt.paid)}</b></>}
            {Number(receipt.balance_due) > 0 && (
              <>
                {" "}
                · {t("pos.balanceDueLabel")}: <b>{money(receipt.balance_due)}</b>
              </>
            )}
            {receipt.document_type === "invoice" && change !== null && change >= 0 && tendered !== "" && (
              <>
                <br />
                {t("pos.changeLabel")}: <b>{money(change)}</b>
              </>
            )}
          </p>
          <div className="form-actions">
            <button className="btn btn-primary" autoFocus onClick={reset}>
              {receipt.document_type === "quotation" ? t("إغلاق") : t("pos.newSale")}
            </button>
            <button className="btn" disabled={dl.busy} onClick={() => void dl.run(() => api.download(receipt.document_type === "quotation" ? `/sales-orders/${receipt.order_id}/quotation.pdf` : `/sales-orders/${receipt.order_id}/pdf`, `${receipt.document_type === "quotation" ? "quotation" : "invoice"}-SO-${receipt.order_id}.pdf`))}>
              {receipt.document_type === "quotation" ? t("تنزيل بيان الأسعار PDF") : t("pos.invoicePdf")}
            </button>
            <button className="btn" disabled={dl.busy} onClick={() => void dl.run(() => api.download(`/sales-orders/${receipt.order_id}/receipt`, `receipt-SO-${receipt.order_id}.pdf`))}>
              {t("pos.receipt80")}
            </button>
            {/* طباعة حرارية مباشرة عبر WebUSB — العربية ترسم على canvas ثم raster */}
            <button
              className="btn-print pill-lg"
              disabled={thermal.busy}
              title={t("طابعة حرارية USB — Chrome/Edge فقط")}
              onClick={() => void thermal.run(async () => {
                const lines: ThermalLine[] = [
                  { center: "MOZAD ERP", big: true },
                  { center: documentType === "quotation" ? t("بيان أسعار") : t("فاتورة بيع") },
                  { divider: true },
                  { right: `SO-${receipt.order_id}`, left: dateTime(receipt.created_at ?? new Date().toISOString()) },
                  ...(receipt.customer_name ? [{ right: `${t("العميل")}: ${receipt.customer_name}` }] : []),
                  { divider: true },
                  ...cart.map((l) => ({ right: l.product.name.slice(0, 24), left: `${l.quantity} × ${money(l.price)}` })),
                  { divider: true },
                  { right: t("الإجمالي"), left: money(total) },
                  ...(discountCents > 0 ? [{ right: t("الخصم"), left: money(discountAmount) }] : []),
                  { right: t("ضريبة القيمة المضافة"), left: money(vatAmount) },
                  { right: t("الإجمالي المستحق"), left: money(grandDue), bold: true },
                  ...(documentType === "invoice" && receipt.paid ? [{ right: t("المدفوع"), left: money(receipt.paid) }] : []),
                  ...(Number(receipt.balance_due) > 0 ? [{ right: t("المتبقي"), left: money(receipt.balance_due), bold: true }] : []),
                  ...(change !== null && change >= 0 && tendered !== "" ? [{ right: t("الباقي للعميل"), left: money(change), bold: true }] : []),
                ];
                await printThermal(lines, "شكراً لزيارتكم — MOZAD");
              })}
            >
              {thermal.busy ? t("جارٍ الطباعة…") : t("حرارية")}
            </button>
          </div>
          {thermal.error && <Alert>{thermal.error}</Alert>}
        </Modal>
      )}

      {previewOrder && (
        <Modal title={`${t("معاينة الفاتورة")} SO-${previewOrder.id}`} fullscreen onClose={() => setPreviewOrder(null)}>
          <p className="muted">
            {dateTime(previewOrder.created_at)} · {t("الحالة")}: <b>{previewOrder.status}</b>
            {previewOrder.customer_name ? <> · {t("العميل")}: <b>{previewOrder.customer_name}</b></> : null}
          </p>
          <div className="table-wrap">
            <table>
              <thead><tr><th>{t("الصنف")}</th><th>{t("الكمية")}</th><th>{t("السعر")}</th><th className="num">{t("الإجمالي")}</th></tr></thead>
              <tbody>
                {(previewOrder.items ?? []).filter((it: any) => Number(it.quantity) > 0).map((it: any) => (
                  <tr key={it.id}>
                    <td>{it.product_name || `#${it.product_id}`}</td>
                    <td>{it.quantity}</td>
                    <td>{money(Number(it.unit_price))}</td>
                    <td className="num">{money(Number(it.quantity) * Number(it.unit_price))}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p style={{ fontWeight: 700, textAlign: "center", margin: "10px 0 4px" }}>
            {t("الإجمالي")}: {money(Number(previewOrder.total_amount))}
            {Number(previewOrder.tax_amount) > 0 ? <> · {t("الضريبة")}: {money(Number(previewOrder.tax_amount))}</> : null}
            {Number(previewOrder.balance_due) > 0 ? <> · {t("المتبقي")}: {money(Number(previewOrder.balance_due))}</> : null}
          </p>
          <div className="form-actions">
            {isManager && (
              <>
                <button className="btn-edit pill-lg" onClick={() => { const o = previewOrder; setPreviewOrder(null); setEditConfirm(o); }}>{t("تعديل")}</button>
                <button className="btn-delete pill-lg" onClick={() => { const o = previewOrder; setPreviewOrder(null); setDeleteConfirm(o); }}>{t("حذف")}</button>
              </>
            )}
            <button type="button" className="btn" onClick={() => setPreviewOrder(null)}>{t("إغلاق")}</button>
          </div>
        </Modal>
      )}

      {editConfirm && (
        <Modal title={`✏️ ${t("تعديل الفاتورة")} SO-${editConfirm.id}`} onClose={() => setEditConfirm(null)}>
          <div dir="rtl" style={{ marginBottom: 12, padding: "10px 12px", borderRadius: 8, fontSize: 13, background: "#fff4d6", color: "#9a6700" }}>
            ✏️ {t("تُحمّل بنود الفاتورة في السلة للتعديل — وعند الحفظ تتحدث الفاتورة بنفس الرقم، ويُسوّى في الخلفية: فروق المخزون وتكلفته وقيود الإيراد والضريبة ورصيد العميل.")}
          </div>
          {editAct.error && <Alert>{editAct.error}</Alert>}
          <div className="form-actions">
            <button
              className="btn btn-primary"
              disabled={editAct.busy}
              onClick={() => { const target = editConfirm; void editAct.run(async () => { const full = await api.get<any>(`/sales-orders/${target.id}`); await loadOrderIntoCart(full); setEditingOrderId(target.id); setEditConfirm(null); setNotice(t("وضع تعديل الفاتورة:") + ` SO-${target.id} — ` + t("عدّل الأصناف أو الكميات أو الأسعار ثم اضغط حفظ: ستتحدث الفاتورة بنفس الرقم")); }); }}
            >
              {editAct.busy ? t("جارٍ التحميل…") : t("تحميل بنود الفاتورة للتعديل")}
            </button>
            <button type="button" className="btn" onClick={() => setEditConfirm(null)}>{t("إلغاء")}</button>
          </div>
        </Modal>
      )}

      {deleteConfirm && (
        <Modal title={`🗑 ${t("حذف الفاتورة")} SO-${deleteConfirm.id}`} onClose={() => setDeleteConfirm(null)}>
          <div dir="rtl" style={{ marginBottom: 12, padding: "10px 12px", borderRadius: 8, fontSize: 13, background: "#fee4e2", color: "#b42318" }}>
            ⚠️ {t("سيُنشأ مرتجع كامل آلي للفاتورة: يعكس المخزون وتكلفته والإيراد والضريبة، وتُوضع الفاتورة بحالة «ملغاة». المبلغ المدفوع يصبح رصيدًا دائنًا على حساب العميل (بدون رد نقدي تلقائي).")} <b dir="ltr">SO-{deleteConfirm.id}</b>
          </div>
          {delAct.error && <Alert>{delAct.error}</Alert>}
          <div className="form-actions">
            <button
              className="btn-delete"
              disabled={delAct.busy}
              onClick={() => { const target = deleteConfirm; void delAct.run(async () => { await api.post(`/sales-orders/${target.id}/reverse`, {}); invoices.reload(); setDeleteConfirm(null); setNotice(`🗑 ${t("تم إلغاء الفاتورة")} SO-${target.id} — ${t("أُنشئ مرتجع كامل وأصبح المبلغ المدفوع رصيدًا دائنًا للعميل")}`); }); }}
            >
              {delAct.busy ? t("جارٍ التنفيذ…") : t("تأكيد إلغاء الفاتورة")}
            </button>
            <button type="button" className="btn" onClick={() => setDeleteConfirm(null)}>{t("إلغاء")}</button>
          </div>
        </Modal>
      )}
    </>
  );
}
