/** بطاقة إعدادات الشركة المحاسبية — حد اعتماد القيود وتاريخ قفل الحسابات (مقسّم من CompanyAdmin.tsx). */
import { useState } from "react";
import { api } from "../../api";
import { toast } from "../../toast";
import type { Fetched } from "../../hooks";
import type { Company } from "../../types";
import { Field } from "../../ui";

/** إعدادات الشركة المحاسبية: حد اعتماد القيود للمدير وتاريخ قفل الحسابات (Lock Date). */
export function AccountingSettingsCard({ currentCompany, busy }: { currentCompany: Fetched<Company>; busy: boolean }) {
  const [jeThreshold, setJeThreshold] = useState<string>(() => {
    const v = (currentCompany.data as any)?.je_approval_threshold;
    return v == null ? "" : String(v);
  });
  const [lockDate, setLockDate] = useState<string>(() => {
    const v = (currentCompany.data as any)?.accounting_lock_date;
    return v == null ? "" : String(v);
  });
  return (
    <div className="card" style={{ padding: 20, marginBottom: 16 }}>
      <h2 style={{ margin: "0 0 12px" }}>إعدادات الشركة</h2>
      <form onSubmit={async (e) => {
        e.preventDefault();
        try {
          await api.patch("/company", {
            je_approval_threshold: jeThreshold === "" ? null : jeThreshold,
            accounting_lock_date: lockDate === "" ? null : lockDate,
          });
          toast("تم حفظ إعدادات الشركة بنجاح");
        } catch (err) { toast((err as Error).message, "error"); }
      }} className="form-grid">
        <Field label="حد اعتماد القيود" hint="القيود فوق هذا المبلغ من الموظفين تنتظر اعتماد مدير — فارغ = معطّل">
          <input dir="ltr" type="number" step="0.01" min={0} value={jeThreshold} placeholder="معطّل" onChange={(e) => setJeThreshold(e.target.value)} />
        </Field>
        <Field label="تاريخ قفل الحسابات (Lock Date)" hint="يمنع إدخال أو ترحيل أي قيود/سندات بتاريخ أقدم من أو يساوي هذا التاريخ">
          <input type="date" value={lockDate} onChange={(e) => setLockDate(e.target.value)} />
        </Field>
        <button type="submit" className="btn btn-primary" disabled={busy}>حفظ الإعدادات</button>
      </form>
    </div>
  );
}
