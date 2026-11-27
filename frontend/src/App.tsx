import { Navigate, Route, Routes } from "react-router-dom";
import { lazy, Suspense, useEffect, type ReactNode } from "react";
import { ToastHost } from "./toast";
import { useAuth } from "./auth";
import { useI18n } from "./i18n";
import Layout from "./Layout";
const Login = lazy(() => import("./pages/Login"));
const Dashboard = lazy(() => import("./pages/Dashboard"));
const Products = lazy(() => import("./pages/Products"));
const WarehouseBalances = lazy(() => import("./pages/WarehouseBalances"));
const IncomingStock = lazy(() => import("./pages/IncomingStock"));
const OutgoingStock = lazy(() => import("./pages/OutgoingStock"));
const Eta = lazy(() => import("./pages/Eta"));
const PriceLists = lazy(() => import("./pages/PriceLists"));
const LowStock = lazy(() => import("./pages/LowStock"));
const ReportsInventory = lazy(() => import("./pages/Reports").then((m) => ({ default: m.ReportsInventory })));
const ReportsPayables = lazy(() => import("./pages/Reports").then((m) => ({ default: m.ReportsPayables })));
const ReportsProfit = lazy(() => import("./pages/Reports").then((m) => ({ default: m.ReportsProfit })));
const ReportsPurchases = lazy(() => import("./pages/Reports").then((m) => ({ default: m.ReportsPurchases })));
const ReportsReceivables = lazy(() => import("./pages/Reports").then((m) => ({ default: m.ReportsReceivables })));
const ReportsSales = lazy(() => import("./pages/Reports").then((m) => ({ default: m.ReportsSales })));
const ReportsStockAnalytics = lazy(() => import("./pages/Reports").then((m) => ({ default: m.ReportsStockAnalytics })));
const ReportsAnalytics = lazy(() => import("./pages/ReportsAnalytics").then((m) => ({ default: m.ReportsAnalytics })));
const PendingActions = lazy(() => import("./pages/PendingActions"));
const Notifications = lazy(() => import("./pages/Notifications"));
const Taxes = lazy(() => import("./pages/Taxes").then((m) => ({ default: m.Taxes })));
const Budgets = lazy(() => import("./pages/Budgets"));
const Lots = lazy(() => import("./pages/Lots"));
const Quality = lazy(() => import("./pages/Quality"));
const DataIOCustomers = lazy(() => import("./pages/DataIO").then((m) => ({ default: m.DataIOCustomers })));
const DataIOSuppliers = lazy(() => import("./pages/DataIO").then((m) => ({ default: m.DataIOSuppliers })));
const DataIOWarehouses = lazy(() => import("./pages/DataIO").then((m) => ({ default: m.DataIOWarehouses })));
const Boms = lazy(() => import("./pages/Boms"));
const Mrp = lazy(() => import("./pages/Mrp"));
const ProductionOrders = lazy(() => import("./pages/ProductionOrders"));
const ProductionReports = lazy(() => import("./pages/ProductionReports"));
const ProductionFloor = lazy(() => import("./pages/ProductionFloor"));
const WorkCenters = lazy(() => import("./pages/WorkCenters"));
const Customers = lazy(() => import("./pages/MasterData").then((m) => ({ default: m.Customers })));
const Suppliers = lazy(() => import("./pages/MasterData").then((m) => ({ default: m.Suppliers })));
const Warehouses = lazy(() => import("./pages/MasterData").then((m) => ({ default: m.Warehouses })));
const HrAttendancePage = lazy(() => import("./pages/HR").then((m) => ({ default: m.HrAttendancePage })));
const HrEmployees = lazy(() => import("./pages/HR").then((m) => ({ default: m.HrEmployees })));
const HrEmployeeProfile = lazy(() => import("./pages/HR").then((m) => ({ default: m.HrEmployeeProfile })));
const HrLeaves = lazy(() => import("./pages/HR").then((m) => ({ default: m.HrLeaves })));
const HrPayrollPage = lazy(() => import("./pages/HR").then((m) => ({ default: m.HrPayrollPage })));
const HrSelfService = lazy(() => import("./pages/HR").then((m) => ({ default: m.HrSelfService })));
const HrSettings = lazy(() => import("./pages/HR").then((m) => ({ default: m.HrSettings })));
const HrTalentPage = lazy(() => import("./pages/HR").then((m) => ({ default: m.HrTalentPage })));
const PurchaseOrders = lazy(() => import("./pages/Orders").then((m) => ({ default: m.PurchaseOrders })));
const SalesOrders = lazy(() => import("./pages/Orders").then((m) => ({ default: m.SalesOrders })));
const Payments = lazy(() => import("./pages/Accounts"));
const Accounting = lazy(() => import("./pages/Accounting"));
const AuditLog = lazy(() => import("./pages/AuditLog"));
const Shifts = lazy(() => import("./pages/Shifts"));
const SalesReps = lazy(() => import("./pages/SalesReps"));
const Crm = lazy(() => import("./pages/Crm"));
const Stocktakes = lazy(() => import("./pages/Stocktakes"));
const Transfers = lazy(() => import("./pages/Transfers"));
const Pos = lazy(() => import("./pages/Pos"));
const Returns = lazy(() => import("./pages/Returns"));
const Users = lazy(() => import("./pages/Users"));
const CompanyAdmin = lazy(() => import("./pages/CompanyAdmin"));
const DocTemplatesPage = lazy(() => import("./pages/DocTemplatesPage"));
const ErrorLogPage = lazy(() => import("./pages/ErrorLogPage"));
const SwitchCompany = lazy(() => import("./pages/SwitchCompany"));
const Permissions = lazy(() => import("./pages/Permissions"));
import { Loading } from "./ui";

/** حارس مسار: يعرض رسالة بدل الصفحة إن غابت الصلاحية (الخادم يحمي الحقيقة دائماً). */
function Guard({ perm, children }: { perm: string; children: ReactNode }) {
  const { can } = useAuth();
  if (can(perm)) return <>{children}</>;
  return (
    <div className="card" style={{ padding: 24, textAlign: "center" }}>
      <h3>🔒 لا تملك صلاحية الوصول لهذه الشاشة</h3>
      <p style={{ color: "var(--muted)" }}>
        الصلاحية المطلوبة: <code>{perm}</code> — تواصل مع مدير النظام لمنحها لك من شاشة الصلاحيات.
      </p>
    </div>
  );
}

/** منع أي قيم سالبة: الحقول الرقمية لا تقبل "-" نهائيًا (الكتابة أو اللصق) */
function useNoNegativeInputs() {
  useEffect(() => {
    const isNumericField = (el: EventTarget | null): el is HTMLInputElement =>
      el instanceof HTMLInputElement &&
      (el.type === "number" ||
        (el.type === "text" && (el.inputMode === "decimal" || el.inputMode === "numeric")));
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.key === "-" || e.key === "Minus" || e.key === "Subtract") && isNumericField(e.target)) e.preventDefault();
    };
    const setName = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
    const setNative = (el: HTMLInputElement, v: string) => {
      if (!setName) return;
      setName.call(el, v);
      el.dispatchEvent(new Event("input", { bubbles: true }));
    };
    const strip = (el: HTMLInputElement) => {
      const clean = el.value.replace(/^-+/, "");
      if (clean !== el.value) setNative(el, clean);
    };
    const onInput = (e: Event) => {
      if (e instanceof InputEvent && isNumericField(e.target) && e.target.value.startsWith("-")) strip(e.target);
    };
    const onPaste = (e: ClipboardEvent) => {
      if (e.target instanceof HTMLInputElement && isNumericField(e.target) && /-\s*\d/.test(e.clipboardData?.getData("text") ?? "")) {
        e.preventDefault();
        const clean = (e.clipboardData?.getData("text") ?? "").replace(/-\s*(?=\d)/g, "");
        setNative(e.target, clean);
      }
    };
    document.addEventListener("keydown", onKeyDown, true);
    document.addEventListener("input", onInput, true);
    document.addEventListener("paste", onPaste, true);
    return () => {
      document.removeEventListener("keydown", onKeyDown, true);
      document.removeEventListener("input", onInput, true);
      document.removeEventListener("paste", onPaste, true);
    };
  }, []);
}

function LicenseBlockedScreen() {
  const { t } = useI18n();
  const { logout } = useAuth();
  return (
    <div dir="rtl" style={{ minHeight: "100vh", display: "grid", placeItems: "center", background: "#f6f8fa", padding: 20 }}>
      <div className="card card-pad" style={{ maxWidth: 460, textAlign: "center" }}>
        <div style={{ fontSize: 44, marginBottom: 8 }}>🔒</div>
        <h2 style={{ margin: "0 0 10px", color: "#b42318" }}>{t("انتهت رخصة استخدام البرنامج")}</h2>
        <p style={{ margin: "0 0 6px", fontSize: 14 }}>
          {t("انتهت مدة ترخيص هذه الشركة — جميع العمليات متوقفة حتى التجديد.")}
        </p>
        <p className="muted" style={{ fontSize: 13, margin: "0 0 14px" }}>
          {t("مدير الشركة يمكنه الدخول والتجديد بكلمة سر التجديد المحفوظة من صفحة إدارة الشركات ← قسم الترخيص.")}
        </p>
        <button className="btn" onClick={logout}>{t("تسجيل الخروج")}</button>
      </div>
    </div>
  );
}

function useIntegerQuantityInputs() {
  const { can } = useAuth();
  useEffect(() => {
    if (!can("inventory.product.integer_quantity")) return;
    const isQuantityField = (el: EventTarget | null): el is HTMLInputElement => {
      if (!(el instanceof HTMLInputElement) || (el.type !== "number" && el.type !== "text")) return false;
      const semantic = [el.getAttribute("aria-label"), el.name, el.id, el.placeholder]
        .filter(Boolean).join(" ").toLowerCase();
      const scope = el.closest(".field, label, [role='group']");
      const cell = el.closest("td");
      const row = cell?.parentElement;
      const table = cell?.closest("table");
      const columnIndex = cell && row ? [...row.children].indexOf(cell) : -1;
      const columnHeader = table && columnIndex >= 0
        ? table.querySelectorAll("thead th, tr th")[columnIndex]?.textContent ?? ""
        : "";
      const context = `${semantic} ${scope?.textContent ?? ""} ${columnHeader}`.toLowerCase();
      return /(كمية|الكمي|كميه|\bqty\b|quantity)/i.test(context);
    };
    const stripFraction = (el: HTMLInputElement) => {
      if (!isQuantityField(el) || !/[.,٫]\d/.test(el.value)) return;
      const clean = el.value.replace(/([.,٫])\d.*$/, "");
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
      setter?.call(el, clean);
      el.dispatchEvent(new Event("input", { bubbles: true }));
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (isQuantityField(event.target) && [".", ",", "٫"].includes(event.key)) event.preventDefault();
    };
    const onInput = (event: Event) => { if (event.target instanceof HTMLInputElement) stripFraction(event.target); };
    const onPaste = (event: ClipboardEvent) => {
      if (isQuantityField(event.target) && /\d[.,٫]\d/.test(event.clipboardData?.getData("text") ?? "")) event.preventDefault();
    };
    document.addEventListener("keydown", onKeyDown, true);
    document.addEventListener("input", onInput, true);
    document.addEventListener("paste", onPaste, true);
    return () => {
      document.removeEventListener("keydown", onKeyDown, true);
      document.removeEventListener("input", onInput, true);
      document.removeEventListener("paste", onPaste, true);
    };
  }, [can]);
}

export default function App() {
  const { user, loading, licenseExpired } = useAuth();
  useNoNegativeInputs();
  useIntegerQuantityInputs();

  if (loading) return <Loading />;
  if (user && licenseExpired) return <LicenseBlockedScreen />;
  if (!user) return <Login />;

  return (
    <>
      <ToastHost />
      <Suspense fallback={<Loading />}>
      <Routes>
      <Route element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="products" element={<Guard perm="inventory.product.view"><Products /></Guard>} />
        <Route path="warehouse-balances" element={<Guard perm="inventory.product.stock"><WarehouseBalances /></Guard>} />
        <Route path="incoming-stock" element={<Guard perm="inventory.product.incoming_stock"><IncomingStock /></Guard>} />
        <Route path="outgoing-stock" element={<Guard perm="inventory.product.outgoing_stock"><OutgoingStock /></Guard>} />
        <Route path="low-stock" element={<Guard perm="reports.inventory.low_stock"><LowStock /></Guard>} />
        <Route path="eta" element={<Guard perm="eta.config.view"><Eta /></Guard>} />
        <Route path="price-lists" element={<Guard perm="sales.price_list.view"><PriceLists /></Guard>} />
        <Route path="warehouses" element={<Guard perm="inventory.warehouse.view"><Warehouses /></Guard>} />
        <Route path="lots" element={<Guard perm="inventory.lot.view"><Lots /></Guard>} />
        <Route path="quality" element={<Guard perm="manufacturing.quality.view"><Quality /></Guard>} />
        <Route path="suppliers" element={<Guard perm="purchasing.supplier.view"><Suppliers /></Guard>} />
        <Route path="customers" element={<Guard perm="sales.customer.view"><Customers /></Guard>} />
        <Route path="data-io" element={<Navigate to="/data-io/customers" replace />} />
        <Route path="data-io/customers" element={<Guard perm="admin.dataio.history"><DataIOCustomers /></Guard>} />
        <Route path="data-io/suppliers" element={<Guard perm="admin.dataio.history"><DataIOSuppliers /></Guard>} />
        <Route path="data-io/warehouses" element={<Guard perm="admin.dataio.history"><DataIOWarehouses /></Guard>} />
        <Route path="purchase-orders" element={<Guard perm="purchasing.order.view"><PurchaseOrders /></Guard>} />
        <Route path="sales-orders" element={<Guard perm="sales.order.view"><SalesOrders /></Guard>} />
        <Route path="pos" element={<Guard perm="sales.pos.use"><Pos /></Guard>} />
        <Route path="transfers" element={<Guard perm="inventory.transfer.view"><Transfers /></Guard>} />
        <Route path="stocktakes" element={<Guard perm="inventory.stocktake.view"><Stocktakes /></Guard>} />
        <Route path="shifts" element={<Guard perm="sales.shift.view"><Shifts /></Guard>} />
        <Route path="boms" element={<Guard perm="manufacturing.bom.view"><Boms /></Guard>} />
        <Route path="mrp" element={<Guard perm="manufacturing.bom.view"><Mrp /></Guard>} />
        <Route path="production-orders" element={<Guard perm="manufacturing.order.view"><ProductionOrders /></Guard>} />
        <Route path="production-reports" element={<Guard perm="manufacturing.order.report_summary"><ProductionReports /></Guard>} />
        <Route path="work-centers" element={<Guard perm="manufacturing.work_center.view"><WorkCenters /></Guard>} />
        <Route path="production-floor" element={<Guard perm="manufacturing.order.produce"><ProductionFloor /></Guard>} />
        <Route path="sales-reps" element={<Guard perm="sales.rep.view"><SalesReps /></Guard>} />
        <Route path="crm" element={<Guard perm="crm.lead.view"><Crm /></Guard>} />
        <Route path="hr" element={<Guard perm="hr.employee.view"><Navigate to="/hr/employees" replace /></Guard>} />
        <Route path="hr/employees" element={<Guard perm="hr.employee.view"><HrEmployees /></Guard>} />
        <Route path="hr/employees/:id" element={<Guard perm="hr.employee.view"><HrEmployeeProfile /></Guard>} />
        <Route path="hr/attendance" element={<Guard perm="hr.attendance.view"><HrAttendancePage /></Guard>} />
        <Route path="hr/leaves" element={<Guard perm="hr.leave.view"><HrLeaves /></Guard>} />
        <Route path="hr/payroll" element={<Guard perm="hr.payroll.view"><HrPayrollPage /></Guard>} />
        <Route path="hr/settings" element={<Guard perm="hr.job_title.view"><HrSettings /></Guard>} />
        <Route path="hr/talent" element={<Guard perm="hr.posting.view"><HrTalentPage /></Guard>} />
        <Route path="hr/me" element={<HrSelfService />} />
        <Route path="returns" element={<Navigate to="/sales-returns" replace />} />
        <Route path="sales-returns" element={<Guard perm="sales.return.view"><Returns lockKind="sales" /></Guard>} />
        <Route path="purchase-returns" element={<Guard perm="purchasing.return.view"><Returns lockKind="purchase" /></Guard>} />
        <Route path="payments" element={<Guard perm="accounting.payment.view"><Payments /></Guard>} />
        <Route path="accounting" element={<Guard perm="accounting.account.view"><Accounting /></Guard>} />
  <Route path="chart-of-accounts" element={<Navigate to="/accounting" replace />} />
        <Route path="reports" element={<Navigate to="/reports/sales" replace />} />
        <Route path="reports/sales" element={<Guard perm="reports.sales.summary"><ReportsSales /></Guard>} />
        <Route path="reports/exec" element={<Guard perm="reports.analytics.exec"><ReportsAnalytics /></Guard>} />
        <Route path="pending-actions" element={<Guard perm="reports.analytics.exec"><PendingActions /></Guard>} />
        <Route path="notifications" element={<Notifications />} />
        <Route path="reports/profit" element={<Guard perm="reports.sales.profit"><ReportsProfit /></Guard>} />
        <Route path="reports/purchases" element={<Guard perm="reports.purchasing.summary"><ReportsPurchases /></Guard>} />
        <Route path="reports/inventory" element={<Guard perm="reports.inventory.valuation"><ReportsInventory /></Guard>} />
        <Route path="reports/analytics" element={<Guard perm="reports.inventory.stock_analytics"><ReportsStockAnalytics /></Guard>} />
        <Route path="reports/receivables" element={<Guard perm="reports.sales.receivables"><ReportsReceivables /></Guard>} />
        <Route path="reports/payables" element={<Guard perm="reports.purchasing.payables"><ReportsPayables /></Guard>} />
        <Route path="taxes" element={<Guard perm="taxes.vat.view"><Taxes /></Guard>} />
        <Route path="budgets" element={<Guard perm="accounting.budget.view"><Budgets /></Guard>} />
        <Route path="audit" element={<Guard perm="admin.audit.view"><AuditLog /></Guard>} />
        <Route path="error-logs" element={<Guard perm="admin.errors.view"><ErrorLogPage /></Guard>} />
        <Route path="users" element={<Guard perm="admin.user.view"><Users /></Guard>} />
        <Route path="permissions" element={<Guard perm="admin.user.permissions_manage"><Permissions /></Guard>} />
        <Route path="company" element={<Guard perm="admin.company.view"><CompanyAdmin /></Guard>} />
        <Route path="doc-templates" element={<Guard perm="admin.doctemplates.view"><DocTemplatesPage /></Guard>} />
        <Route path="platform/companies" element={<Navigate to="/" replace />} />
        <Route path="switch-company" element={<SwitchCompany />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
      </Suspense>
    </>
  );
}
