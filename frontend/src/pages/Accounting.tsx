/** المحاسبة — الصفحة الأم: تبويبات الوحدات المستخرجة من الملف الأحادي السابق. */
import { useState } from "react";
import { PageHeader } from "../ui";
import { useAuth } from "../auth";
import { CoaTab } from "./accounting/CoaTab";
import { CostCentersTab } from "./accounting/CostCentersTab";
import { FiscalYearsTab } from "./accounting/FiscalYearsTab";
import { FixedAssetsTab } from "./accounting/FixedAssetsTab";
import { RecurringTab } from "./accounting/RecurringTab";
import { BankRecTab } from "./accounting/BankRecTab";
import { JournalsTab } from "./accounting/JournalsTab";
import { LedgerTab } from "./accounting/LedgerTab";
import { ReportsTab } from "./accounting/ReportsTab";
import { ReconcileTab } from "./accounting/ReconcileTab";

type Tab = "coa" | "journals" | "ledger" | "costcenters" | "fiscalyears" | "fixedassets" | "reports" | "reconcile" | "recurring" | "bankrec";

const TABS: { key: Tab; label: string }[] = [
  { key: "coa", label: "شجرة الحسابات" },
  { key: "journals", label: "القيود" },
  { key: "ledger", label: "دفتر الأستاذ" },
  { key: "costcenters", label: "مراكز التكلفة" },
  { key: "fiscalyears", label: "السنوات المالية" },
  { key: "fixedassets", label: "الأصول" },
  { key: "reports", label: "التقارير" },
  { key: "reconcile", label: "مطابقة الأرصدة" },
  { key: "recurring", label: "قيود متكررة" },
  { key: "bankrec", label: "مطابقة بنكية" },
];

export default function Accounting() {
  const { user } = useAuth();
  const [tab, setTab] = useState<Tab>("coa");

  return (
    <>
      <PageHeader title="المحاسبة" />
      {user?.accounting_read_only && (
        <div role="status" className="alert" style={{ marginBottom: 12 }}>
          وضع قراءة فقط: يمكنك الاطلاع على بيانات المحاسبة والتدقيق دون إنشاء أو تعديل أو ترحيل.
        </div>
      )}
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 16, borderBottom: "1px solid var(--border)", paddingBottom: 8 }}>
        {TABS.map((tb) => (
          <button key={tb.key} type="button" className={`btn btn-sm ${tab === tb.key ? "btn-primary" : ""}`} onClick={() => setTab(tb.key)}>
            {tb.label}
          </button>
        ))}
      </div>
      {tab === "coa" && <CoaTab />}
      {tab === "journals" && <JournalsTab />}
      {tab === "ledger" && <LedgerTab />}
      {tab === "costcenters" && <CostCentersTab />}
      {tab === "fiscalyears" && <FiscalYearsTab />}
      {tab === "fixedassets" && <FixedAssetsTab />}
      {tab === "reports" && <ReportsTab />}
      {tab === "reconcile" && <ReconcileTab />}
      {tab === "recurring" && <RecurringTab />}
      {tab === "bankrec" && <BankRecTab />}
    </>
  );
}
