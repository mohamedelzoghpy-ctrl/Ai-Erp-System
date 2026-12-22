import { lazy, useEffect, useMemo, useRef, useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useAuth } from "./auth";
import { useI18n } from "./i18n";
import { dateTime, roleLabel } from "./format";
const CompanyAdmin = lazy(() => import("./pages/CompanyAdmin"));
import { Empty, Modal } from "./ui";import { api } from "./api";
import { useFetch, useNow } from "./hooks";
import type { Company } from "./types";

export default function Layout() {
  const { user, logout, isPlatformAdmin, can } = useAuth();
  const { t, lang, setLang } = useI18n();
  const navigate = useNavigate();
  const [menuOpen, setMenuOpen] = useState(false);
  const menuButton = useRef<HTMLButtonElement>(null);
  const companies = useFetch(() => (isPlatformAdmin ? api.get<Company[]>("/platform/companies") : api.get<Company[]>("/auth/companies")), "my-companies");
  const pending = useFetch(() => (can("inventory.transfer.view") ? api.get<{ count: number }>("/stock-transfers/pending-count") : Promise.resolve({ count: 0 })), "pending-transfers");
  const link = ({ isActive }: { isActive: boolean }) => (isActive ? "active" : undefined);
  const activeCompany = companies.data?.find((c) => c.id === user?.active_company_id);
  const now = useNow();
  // رخصة الاستخدام: تنبيه مرئي بالأيام المتبقية — الإدارة من شاشة إدارة الشركات (مدير المنصة).
  const licenseInfo = (() => {
    if (!activeCompany?.license_until) return null;
    const days = Math.ceil((new Date(activeCompany.license_until).getTime() - now) / 86400000);
    return { days, expired: days < 0, until: activeCompany.license_until };
  })();
  const showCompanySwitch = isPlatformAdmin || (companies.data?.length ?? 0) > 1;
  const [companyAdminOpen, setCompanyAdminOpen] = useState(false);
  // الوضع الداكن: تبديل يُطبَّق فورًا ويُحفظ في المتصفح
  const [theme, setTheme] = useState<"light" | "dark">(() => (document.documentElement.dataset.theme === "dark" ? "dark" : "light"));
  const toggleTheme = () => {
    const next = theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("theme", next);
    setTheme(next);
  };
  // ==== بحث سريع Ctrl+K: لوحة تنقل فوري بين كل الشاشات المسموح بها ====
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [paletteQuery, setPaletteQuery] = useState("");
  const [paletteIndex, setPaletteIndex] = useState(0);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && (e.key === "k" || e.key === "K")) {
        e.preventDefault();
        setPaletteOpen(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const closePalette = () => { setPaletteOpen(false); setPaletteQuery(""); setPaletteIndex(0); };
  // رسالة ترحيب للموظف بعد تسجيل الدخول — تظهر مرة واحدة لكل جلسة دخول ثم تختفي.
  const [welcome, setWelcome] = useState(false);
  useEffect(() => {
    if (!user || sessionStorage.getItem("erp_welcome") !== "1") return;
    const start = window.setTimeout(() => {
      sessionStorage.removeItem("erp_welcome");
      setWelcome(true);
    }, 0);
    const stop = window.setTimeout(() => setWelcome(false), 6000);
    return () => { window.clearTimeout(start); window.clearTimeout(stop); };
  }, [user]);
  const welcomeGreeting = new Date(now).getHours() < 12 ? t("welcome.morning") : t("welcome.evening");
  // كل الأقسام مطوية افتراضياً — عند تسجيل الدخول وإعادة التحميل.
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const toggle = (k: string) => {
    if (openForUser !== user?.id) {
      setOpenForUser(user?.id);
      setOpen({ [k]: true });
    } else {
      setOpen((s) => ({ ...s, [k]: !s[k] }));
    }
  };

  // أقسام القائمة مطوية تلقائيًا عند تبديل المستخدم، دون مزامنة حالة إضافية بعد العرض.
  const [openForUser, setOpenForUser] = useState(user?.id);
  const visibleOpen = openForUser === user?.id ? open : {};

  // القوائم تتولد من الصلاحيات — أي رابط بلا صلاحية لا يظهر إطلاقاً.
  const navSections: { key: string; title: string; items: { to: string; label: string; perm: string }[] }[] = [
    {
      key: "inv",
      title: t("nav.inventory"),
      items: [
        { to: "/products", label: t("nav.products"), perm: "inventory.product.view" },
        { to: "/warehouses", label: t("nav.warehouses"), perm: "inventory.warehouse.view" },
        { to: "/lots", label: t("nav.lots"), perm: "inventory.lot.view" },
        { to: "/warehouse-balances", label: t("nav.warehouseBalances"), perm: "inventory.product.stock" },
        { to: "/incoming-stock", label: t("inventory.incomingStock"), perm: "inventory.product.incoming_stock" },
        { to: "/outgoing-stock", label: t("inventory.outgoingStock"), perm: "inventory.product.outgoing_stock" },
        { to: "/low-stock", label: t("dashboard.lowStockAlerts"), perm: "reports.inventory.low_stock" },
        { to: "/transfers", label: t("nav.transfers"), perm: "inventory.transfer.view" },
        { to: "/stocktakes", label: t("nav.stocktakes"), perm: "inventory.stocktake.view" },
      ],
    },
    {
      key: "pur",
      title: t("nav.purchasing"),
      items: [
        { to: "/purchase-orders", label: t("nav.purchasePoint"), perm: "purchasing.order.view" },
        { to: "/purchase-returns", label: t("nav.purchaseReturns"), perm: "purchasing.return.view" },
        { to: "/suppliers", label: t("nav.suppliers"), perm: "purchasing.supplier.view" },
      ],
    },
    {
      key: "sal",
      title: t("nav.sales"),
      items: [
        { to: "/pos", label: t("nav.pos"), perm: "sales.pos.use" },
        { to: "/sales-returns", label: t("nav.salesReturns"), perm: "sales.return.view" },
        { to: "/sales-orders", label: t("nav.salesOrders"), perm: "sales.order.view" },
        { to: "/shifts", label: t("nav.shifts"), perm: "sales.shift.view" },
        { to: "/sales-reps", label: t("nav.salesReps"), perm: "sales.rep.view" },
        { to: "/crm", label: t("nav.crm"), perm: "crm.lead.view" },
        { to: "/customers", label: t("nav.customers"), perm: "sales.customer.view" },
      ],
    },
    {
      key: "acc",
      title: t("nav.accounts"),
      items: [
        { to: "/payments", label: t("nav.payments"), perm: "accounting.payment.view" },
        { to: "/accounting", label: t("nav.accounting"), perm: "accounting.account.view" },
        { to: "/budgets", label: t("الموازنات"), perm: "accounting.budget.view" },
      ],
    },
    {
      key: "man",
      title: t("nav.manufacturing"),
      items: [
        { to: "/boms", label: t("nav.boms"), perm: "manufacturing.bom.view" },
        { to: "/mrp", label: t("تخطيط الاحتياجات (MRP)"), perm: "manufacturing.bom.view" },
        { to: "/production-orders", label: t("nav.productionOrders"), perm: "manufacturing.order.view" },
        { to: "/work-centers", label: t("مراكز العمل"), perm: "manufacturing.work_center.view" },
        { to: "/quality", label: t("nav.quality"), perm: "manufacturing.quality.view" },
        { to: "/production-reports", label: t("nav.productionReports"), perm: "manufacturing.order.report_summary" },
        { to: "/production-floor", label: t("nav.productionFloor"), perm: "manufacturing.order.produce" },
      ],
    },
    {
      key: "hr",
      title: t("nav.hr"),
      items: [
        { to: "/hr/me", label: t("nav.hrSelfService"), perm: "hr.me.use" },
        { to: "/hr/employees", label: t("nav.hrEmployees"), perm: "hr.employee.view" },
        { to: "/hr/attendance", label: t("nav.hrAttendance"), perm: "hr.attendance.view" },
        { to: "/hr/leaves", label: t("nav.hrLeaves"), perm: "hr.leave.view" },
        { to: "/hr/payroll", label: t("nav.hrPayroll"), perm: "hr.payroll.view" },
        { to: "/hr/talent", label: t("nav.hrTalent"), perm: "hr.posting.view" },
        { to: "/hr/settings", label: t("nav.hrSettings"), perm: "hr.job_title.view" },
      ],
    },
    {
      key: "usr",
      title: t("nav.users"),
      items: [
        { to: "/notifications", label: t("صندوق الإشعارات"), perm: "hr.me.use" },
        { to: "/users", label: t("nav.userList"), perm: "admin.user.view" },
        { to: "/permissions", label: t("nav.permissions"), perm: "admin.user.permissions_manage" },
        { to: "/doc-templates", label: t("نماذج المستندات"), perm: "admin.doctemplates.view" },
        { to: "/error-logs", label: t("سجل الأخطاء"), perm: "admin.errors.view" },
      ],
    },
    {
      key: "comp",
      title: t("nav.company"),
      items: [{ to: "/company", label: t("nav.branchesSettings"), perm: "admin.company.view" }],
    },
  ];
  navSections.push({
    key: "reports",
    title: t("nav.reports"),
    items: [
      { to: "/reports/exec", label: t("nav.reports.exec"), perm: "reports.analytics.exec" },
      { to: "/pending-actions", label: t("بانتظار إجراء"), perm: "reports.analytics.exec" },
      { to: "/reports/sales", label: t("nav.reports.sales"), perm: "reports.sales.summary" },
      { to: "/reports/profit", label: t("nav.reports.profit"), perm: "reports.sales.profit" },
      { to: "/reports/purchases", label: t("nav.reports.purchases"), perm: "reports.purchasing.summary" },
      { to: "/reports/inventory", label: t("nav.reports.inventory"), perm: "reports.inventory.valuation" },
      { to: "/reports/analytics", label: t("nav.reports.analytics"), perm: "reports.inventory.stock_analytics" },
      { to: "/reports/receivables", label: t("nav.reports.receivables"), perm: "reports.sales.receivables" },
      { to: "/reports/payables", label: t("nav.reports.payables"), perm: "reports.purchasing.payables" },
    ],
  });
  navSections.push({
    key: "taxes",
    title: t("الضرائب"),
    items: [{ to: "/taxes", label: t("مركز الضرائب"), perm: "taxes.vat.view" }],
  });
  navSections.push({
    key: "pricelists",
    title: t("قوائم الأسعار"),
    items: [
      { to: "/price-lists", label: t("إدارة قوائم الأسعار"), perm: "sales.price_list.view" },
    ],
  });
  navSections.push({
    key: "eta",
    title: t("الفاتورة الإلكترونية"),
    items: [
      { to: "/eta", label: t("الإعداد وسجل الإرسال"), perm: "eta.config.view" },
    ],
  });
  navSections.push({
    key: "dataio",
    title: t("nav.reports.dataio"),
    items: [
      { to: "/data-io/customers", label: t("nav.reports.dataioCustomers"), perm: "admin.dataio.history" },
      { to: "/data-io/suppliers", label: t("nav.reports.dataioSuppliers"), perm: "admin.dataio.history" },
      { to: "/data-io/warehouses", label: t("nav.reports.dataioWarehouses"), perm: "admin.dataio.history" },
    ],
  });

  // ==== الأقسام المخفية: سحب فردي لكود nav.<section>.view يخفي القسم كاملاً ====
  // الافتراضي ظاهر كما كان — القائمة المحفوظة من /auth/me (hidden_nav_sections)
  // تُلغي ظهور المجموعة بأكملها من القائمة ومن لوحة البحث السريع معًا.
  const hiddenNavKeys: string[] = user?.hidden_nav_sections ?? [];
  // navSections يُعاد بناؤها كل رسم من الصلاحيات، فاستخدام useMemo هنا بلا فائدة
  // وكان يفرض اعتمادًا محسوبًا (join) يخالف react-hooks/use-memo. الفلترة رخيصة.
  const visibleNavSections = navSections.filter((sec) => !hiddenNavKeys.includes(sec.key));

  // ==== عناصر لوحة البحث السريع: كل الشاشات المسموح بها لصلاحيات المستخدم ====
  const paletteItems = useMemo(
    () =>
      visibleNavSections.flatMap((sec) =>
        sec.items
          .filter((it) => can(it.perm))
          .map((it) => ({ to: it.to, label: it.label, section: sec.title })),
      ),
    // navSections تُبنى من الصلاحيات — إعادة الحساب مع تغيّرها مقصود
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [visibleNavSections, can, t, lang],
  );
  const pq = paletteQuery.trim().toLowerCase();
  const paletteResults = pq
    ? paletteItems.filter((it) => it.label.toLowerCase().includes(pq) || it.section.toLowerCase().includes(pq) || it.to.toLowerCase().includes(pq))
    : paletteItems;

  const section = (key: string, title: string, children: React.ReactNode) => (
    <>
      <button type="button" className="section section-toggle" onClick={() => toggle(key)} aria-expanded={visibleOpen[key]}>
        <span>{title}</span>
        <span className="section-chevron">{visibleOpen[key] ? "▾" : "▸"}</span>
      </button>
      {visibleOpen[key] && children}
    </>
  );

  return (
    <div className="app">
      {welcome && user && (
        <div className="welcome-toast" role="status" aria-live="polite">
          <div className="welcome-title">
            {welcomeGreeting}، <strong>{user.full_name || user.username}</strong> 👋
          </div>
          <div className="welcome-sub">{t("welcome.title")} — {t("welcome.sub")}</div>
        </div>
      )}
      <button type="button" className="mobile-menu" ref={menuButton}
        aria-expanded={menuOpen} aria-controls="main-sidebar"
        onKeyDown={event => { if (event.key === "Escape") setMenuOpen(false); }}
        onClick={() => setMenuOpen(value => !value)}>
        <span aria-hidden="true">{menuOpen ? "×" : "☰"}</span>
        {lang === "ar" ? (menuOpen ? "إغلاق القائمة" : "القائمة") : (menuOpen ? "Close menu" : "Menu")}
        <b dir="ltr">MOZAD</b>
      </button>
      <aside id="main-sidebar" className="sidebar" data-open={menuOpen}
        onKeyDown={event => {
          if (event.key === "Escape" && menuOpen) {
            setMenuOpen(false);
            menuButton.current?.focus();
          }
        }}
        onClick={event => {
          if ((event.target as Element).closest("a, .nav-company-admin")) setMenuOpen(false);
        }}>
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">MZ</div>
          <div className="brand-text">
            <div className="brand-name" aria-label="MOZAD">
              <span style={{ "--i": 0 } as React.CSSProperties}>M</span>
              <span style={{ "--i": 1 } as React.CSSProperties}>O</span>
              <span className="brand-z" style={{ "--i": 2 } as React.CSSProperties}>Z</span>
              <span style={{ "--i": 3 } as React.CSSProperties}>A</span>
              <span style={{ "--i": 4 } as React.CSSProperties}>D</span>
            </div>
            <span className="brand-erp">ERP</span>
          </div>
        </div>
        <nav className="nav">
          <NavLink to="/" end className={link}>{t("nav.dashboard")}</NavLink>
          {visibleNavSections.map((sec) => {
            // إعدادات الشركة تُخفى عن مدير المنصة (يديرها من "إدارة الشركات") —
            // والاستثناء على مستوى العنصر لا المجموعة كي تظهر بقية عناصر المجموعة (نماذج المستندات)
            const visible = sec.items.filter(
              (it) => can(it.perm) && !(sec.key === "comp" && it.to === "/company" && isPlatformAdmin),
            );
            if (!visible.length) return null;
            return section(sec.key, sec.title, (
              <>
                {visible.map((it) => (
                  <NavLink key={it.to} to={it.to} className={link}>{it.label}</NavLink>
                ))}
              </>
            ));
          })}

          {isPlatformAdmin && (
            <button type="button" className="nav-company-admin" onClick={() => setCompanyAdminOpen(true)}>
              {t("nav.companies")}
            </button>
          )}
        </nav>
      </aside>
      <div className="main">
        <header className="topbar">
          {licenseInfo && (
            <span
              className="badge"
              style={
                licenseInfo.expired
                  ? { background: "var(--danger-bg)", color: "var(--danger)", fontWeight: 700 }
                  : licenseInfo.days <= 30
                    ? { background: "var(--warn-bg)", color: "var(--warn)", fontWeight: 700 }
                    : { background: "var(--ok-bg)", color: "var(--ok)" }
              }
              title={`${t("الرخصة تنتهي في")} ${licenseInfo.until}`}
            >
              {licenseInfo.expired
                ? t("license.expired")
                : licenseInfo.days === 0
                  ? t("license.expiresToday")
                  : t("license.expiresIn") + " " + licenseInfo.days + " " + t("common.days")}
            </span>
          )}
          <span className="who">
            {user?.full_name || user?.username} · {user ? roleLabel(user.role, lang, isPlatformAdmin) : ""}
          </span>

          {can("inventory.transfer.view") && (
            <a href="/transfers" style={{ marginInlineStart: 12, position: "relative", textDecoration: "none" }} title={t("transfers.pendingTitle")}>
              🔔
              {(pending.data?.count ?? 0) > 0 && (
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
                  {pending.data?.count}
                </span>
              )}
            </a>
          )}
          <NotifBell />
          <button
            type="button"
            className="btn-company"
            onClick={() => setPaletteOpen(true)}
            title={t("بحث سريع") + " (Ctrl+K)"}
            aria-label={t("بحث سريع")}
          >
            <span aria-hidden="true">⌨️</span>
          </button>
          <button
            type="button"
            className="btn-company"
            onClick={toggleTheme}
            title={theme === "dark" ? t("الوضع الفاتح") : t("الوضع الداكن")}
            aria-label={theme === "dark" ? t("الوضع الفاتح") : t("الوضع الداكن")}
          >
            <span aria-hidden="true">{theme === "dark" ? "☀️" : "🌙"}</span>
          </button>
          {showCompanySwitch && (
            <button type="button" className="btn-company" onClick={() => navigate("/switch-company")} title={t("nav.switchCompany")}>
              <span className="co-swap" aria-hidden="true">⇄</span>
              <span className="co-name">{activeCompany?.name ?? t("nav.switchCompany")}</span>
            </button>
          )}
          <button
            type="button"
            className="btn-lang"
            onClick={() => setLang(lang === "ar" ? "en" : "ar")}
            title={lang === "ar" ? "Switch to English" : "التبديل إلى العربية"}
          >
            <span className="lang-icon" aria-hidden="true">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="10" />
                <line x1="2" y1="12" x2="22" y2="12" />
                <path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z" />
              </svg>
            </span>
            <span className="lang-text">{lang === "ar" ? "English" : "العربية"}</span>
          </button>
          <button type="button" className="btn-logout" onClick={logout} title={t("auth.logout")}>
            <span className="lo-icon" aria-hidden="true">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                <polyline points="16 17 21 12 16 7" />
                <line x1="21" y1="12" x2="9" y2="12" />
              </svg>
            </span>
            <span className="lo-text">{t("auth.logout")}</span>
          </button>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
      {companyAdminOpen && (
        <Modal title={t("nav.companies")} onClose={() => setCompanyAdminOpen(false)} wide fullscreen>
          <CompanyAdmin
            platform
            onSaved={() => {
              setCompanyAdminOpen(false);
              void navigate("/");
            }}
          />
        </Modal>
      )}
      {paletteOpen && (
        <Modal title={t("بحث سريع")} onClose={closePalette}>
          <input
            autoFocus
            value={paletteQuery}
            onChange={(e) => { setPaletteQuery(e.target.value); setPaletteIndex(0); }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setPaletteIndex((i) => Math.min(i + 1, Math.max(paletteResults.length - 1, 0)));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setPaletteIndex((i) => Math.max(i - 1, 0));
              } else if (e.key === "Enter" && paletteResults[paletteIndex]) {
                void navigate(paletteResults[paletteIndex].to);
                closePalette();
              }
            }}
            placeholder={t("اكتب اسم شاشة للتنقل السريع…")}
            style={{ width: "100%", marginBottom: 10 }}
            aria-label={t("بحث سريع")}
          />
          <div style={{ maxHeight: 320, overflowY: "auto", display: "flex", flexDirection: "column", gap: 2 }}>
            {paletteResults.length === 0 ? (
              <Empty>{t("لا نتائج مطابقة")}</Empty>
            ) : (
              paletteResults.map((it, i) => (
                <button
                  key={it.to}
                  type="button"
                  onClick={() => { void navigate(it.to); closePalette(); }}
                  onMouseEnter={() => setPaletteIndex(i)}
                  style={{
                    display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10,
                    padding: "8px 12px", borderRadius: 8, border: "1px solid " + (i === paletteIndex ? "var(--primary)" : "var(--border)"),
                    background: i === paletteIndex ? "var(--surface-2)" : "transparent",
                    color: "var(--text)", cursor: "pointer", textAlign: "right", width: "100%",
                  }}
                >
                  <span style={{ fontWeight: 600 }}>{it.label}</span>
                  <small style={{ color: "var(--muted)" }}>{it.section}</small>
                </button>
              ))
            )}
          </div>
          <div style={{ marginTop: 12, paddingTop: 10, borderTop: "1px solid var(--border)", fontSize: 12, color: "var(--muted)", display: "flex", flexDirection: "column", gap: 4 }}>
            <b style={{ color: "var(--text)" }}>{t("اختصارات لوحة المفاتيح")}</b>
            <span>⌨️ Ctrl+K — {t("بحث سريع")}</span>
            <span>Esc — {t("إغلاق النوافذ")}</span>
            <span>🖥️ {t("في نقاط البيع")}: F2 {t("بحث")} · F4 {t("حفظ")} · F8 {t("تفريغ السلة")}</span>
          </div>
        </Modal>
      )}
    </div>
  );
}

// ==== جرس الإشعارات: صندوق المستخدم الشخصي (unread badge + قائمة + تعليم مقروء) ====
interface NotifItem {
  id: number;
  kind: string;
  title: string;
  body: string;
  ref: string | null;
  link: string | null;
  read_at: string | null;
  created_at: string | null;
}
interface NotifBox {
  unread: number;
  items: NotifItem[];
}

/** تسميات أنواع الإشعارات لعرضها في تفضيلات الإسكات. */
const NOTIF_KINDS: { key: string; label: string; icon: string }[] = [
  { key: "alert", label: "التنبيهات الآلية", icon: "🔔" },
  { key: "ops_digest", label: "الملخص التشغيلي", icon: "📋" },
  { key: "event", label: "أحداث النظام", icon: "⚡" },
];

function NotifBell() {
  const { t } = useI18n();
  const navigate = useNavigate();
  const notifs = useFetch(() => api.get<NotifBox>("/notifications"), "my-notifs");
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  // تحديث دوري خفيف كل 90 ثانية + إغلاق بالنقر خارجه
  useEffect(() => {
    const timer = window.setInterval(() => notifs.reload(), 90_000);
    const onDoc = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("mousedown", onDoc);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const unread = notifs.data?.unread ?? 0;
  const items = notifs.data?.items ?? [];
  const [prefsOpen, setPrefsOpen] = useState(false);
  const muted = useFetch(() => api.get<{ muted_kinds: string[] }>("/notifications/prefs"), "notif-prefs");
  const readCount = items.filter((n) => n.read_at).length;

  const markRead = (n: NotifItem) => {
    if (n.read_at) return;
    void api.post(`/notifications/${n.id}/read`).then(() => notifs.reload());
  };
  /** فتح الإشعار: تعليمه مقروءًا والانتقال إلى صفحته إن كان له رابط. */
  const openNotif = (n: NotifItem) => {
    markRead(n);
    if (n.link) {
      setOpen(false);
      void navigate(n.link);
    }
  };
  const markAll = () => void api.post("/notifications/read-all").then(() => notifs.reload());
  const deleteNotif = (n: NotifItem) => void api.del(`/notifications/${n.id}`).then(() => notifs.reload());
  const clearRead = () => void api.post("/notifications/delete-read").then(() => notifs.reload());
  /** تبديل إسكات نوع: يحفظ التفضيل على الخادم — الأنواع المُسكَتة لا تصل أصلًا. */
  const toggleMute = (kind: string) => {
    const cur = muted.data?.muted_kinds ?? [];
    const next = cur.includes(kind) ? cur.filter((k) => k !== kind) : [...cur, kind];
    void api.put("/notifications/prefs", { muted_kinds: next }).then(() => muted.reload());
  };

  return (
    <div ref={box} style={{ position: "relative" }}>
      <button
        type="button"
        className="btn-company"
        onClick={() => {
          setOpen((v) => !v);
          if (!open) notifs.reload();
        }}
        title={t("الإشعارات")}
        aria-label={t("الإشعارات")}
      >
        <span style={{ position: "relative", fontSize: 15 }} aria-hidden="true">
          🛎️
          {unread > 0 && (
            <span
              style={{
                position: "absolute",
                top: -7,
                insetInlineEnd: -9,
                background: "var(--danger, #dc2626)",
                color: "#fff",
                borderRadius: 999,
                fontSize: 10,
                padding: "1px 5px",
                lineHeight: 1.2,
                fontWeight: 700,
              }}
            >
              {unread > 99 ? "99+" : unread}
            </span>
          )}
        </span>
      </button>
      {open && (
        <div
          style={{
            position: "absolute",
            top: "calc(100% + 8px)",
            insetInlineEnd: 0,
            width: 340,
            maxWidth: "90vw",
            background: "var(--card, #fff)",
            border: "1px solid var(--border, #e2e8f0)",
            borderRadius: 10,
            boxShadow: "0 12px 32px rgba(0,0,0,.18)",
            zIndex: 60,
            overflow: "hidden",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 12px", borderBottom: "1px solid var(--border, #e2e8f0)" }}>
            <b style={{ fontSize: 13 }}>🛎️ {t("الإشعارات")}{unread > 0 ? ` (${unread})` : ""}</b>
            <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
              {readCount > 0 && (
                <button className="linklike" style={{ fontSize: 12 }} onClick={clearRead} title={t("مسح الإشعارات المقروءة")}>
                  🗑 {t("المقروءة")}
                </button>
              )}
              <button className="linklike" style={{ fontSize: 12 }} onClick={() => setPrefsOpen((v) => !v)} title={t("تفضيلات الإشعارات")}>
                ⚙️
              </button>
              {unread > 0 && (
                <button className="linklike" style={{ fontSize: 12 }} onClick={markAll}>
                  {t("تعليم الكل كمقروء")}
                </button>
              )}
            </div>
          </div>
          {prefsOpen && (
            <div style={{ padding: "8px 12px", borderBottom: "1px solid var(--border, #e2e8f0)", background: "var(--muted-bg, #f8fafc)" }}>
              <div style={{ fontSize: 12, color: "var(--muted, #64748b)", marginBottom: 6 }}>{t("إسكات نوع يوقف إشعاراته لهذا الحساب:")}</div>
              <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
                {NOTIF_KINDS.map((k) => (
                  <label key={k.key} style={{ display: "flex", gap: 5, alignItems: "center", fontSize: 12, cursor: "pointer" }}>
                    <input type="checkbox" checked={muted.data?.muted_kinds?.includes(k.key) ?? false} onChange={() => toggleMute(k.key)} />
                    {k.icon} {t(k.label)}
                  </label>
                ))}
              </div>
            </div>
          )}
          <div style={{ maxHeight: 380, overflowY: "auto" }}>
            {items.length === 0 ? (
              <div style={{ padding: 24, textAlign: "center", color: "var(--muted, #64748b)", fontSize: 13 }}>
                {notifs.loading ? "…" : t("لا إشعارات جديدة")}
              </div>
            ) : (
              items.map((n) => (
                <div
                  key={n.id}
                  onClick={() => openNotif(n)}
                  style={{
                    padding: "10px 12px",
                    borderBottom: "1px solid var(--border, #e2e8f0)",
                    cursor: n.read_at && !n.link ? "default" : "pointer",
                    background: n.read_at ? "transparent" : "var(--primary-bg, #eef3ff)",
                    display: "flex",
                    gap: 8,
                  }}
                >
                  <span style={{ fontSize: 14 }}>{n.kind === "alert" ? "🔔" : n.kind === "ops_digest" ? "📋" : "⚡"}</span>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                      <span style={{ fontSize: 13, fontWeight: n.read_at ? 400 : 700 }}>{n.title}{n.link && <span className="muted" style={{ fontSize: 11 }}> ← {t("فتح")}</span>}</span>
                      <button
                        className="linklike"
                        style={{ fontSize: 11, opacity: 0.6, flexShrink: 0 }}
                        title={t("حذف الإشعار")}
                        onClick={(e) => { e.stopPropagation(); deleteNotif(n); }}
                      >
                        🗑
                      </button>
                    </div>
                    <div style={{ fontSize: 12, color: "var(--muted, #64748b)", whiteSpace: "pre-wrap" }}>{n.body}</div>
                    <div style={{ fontSize: 11, color: "var(--muted, #94a3b8)", marginTop: 2 }}>{n.created_at ? dateTime(n.created_at) : ""}</div>
                  </div>
                </div>
              ))
            )}
          </div>
          <div style={{ padding: "8px 12px", borderTop: "1px solid var(--border, #e2e8f0)", textAlign: "center" }}>
            <button
              className="linklike"
              style={{ fontSize: 12 }}
              onClick={() => { setOpen(false); void navigate("/notifications"); }}
            >
              {t("عرض كل الإشعارات")} ←
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
