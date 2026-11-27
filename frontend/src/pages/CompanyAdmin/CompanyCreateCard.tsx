/** بطاقة إنشاء شركة (لمنصة المورّد) — بيانات الشركة وحدودها ومديرها الأول (مقسّم من CompanyAdmin.tsx). */
import { useState, type FormEvent } from "react";
import { api } from "../../api";
import type { Fetched } from "../../hooks";
import type { Company } from "../../types";
import { Field } from "../../ui";

/** إنشاء شركة جديدة على المنصة: الاسم وحدود المخازن/الخزائن وبيانات المدير الأول. */
export function CompanyCreateCard({ companies, busy, run }: {
  companies: Fetched<Company[]>;
  busy: boolean;
  run: <T>(fn: () => Promise<T>) => Promise<T | undefined>;
}) {
  const [companyName, setCompanyName] = useState("");
  const [adminUsername, setAdminUsername] = useState("");
  const [adminFullName, setAdminFullName] = useState("");
  const [adminPassword, setAdminPassword] = useState("");
  const [companyWarehouseLimit, setCompanyWarehouseLimit] = useState("");
  const [companySafeLimit, setCompanySafeLimit] = useState("");
  const addCompany = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      await api.post("/platform/companies", {
        name: companyName.trim(),
        max_warehouses_per_branch: companyWarehouseLimit ? Number(companyWarehouseLimit) : null,
        max_safes_per_branch: companySafeLimit ? Number(companySafeLimit) : null,
        admin_username: adminUsername.trim(),
        admin_full_name: adminFullName.trim() || null,
        admin_password: adminPassword,
      });
      setCompanyName("");
      setAdminUsername("");
      setAdminFullName("");
      setAdminPassword("");
      setCompanyWarehouseLimit("");
      setCompanySafeLimit("");
      companies.reload();
    });
  };
  return (
    <div className="card" style={{ padding: 20, marginBottom: 16 }}>
      <form onSubmit={addCompany}>
        <button type="submit" className="btn btn-primary" disabled={busy} style={{ marginBottom: 12 }}>إنشاء الشركة</button>
        <div className="form-grid">
          <Field label="اسم الشركة" hint="رمز الشركة سيُنشأ تلقائيًا عند الحفظ"><input value={companyName} onChange={(e) => setCompanyName(e.target.value)} required /></Field>
          <Field label="الحد الأقصى للمخازن لكل فرع"><input type="number" min={1} value={companyWarehouseLimit} onChange={(e) => setCompanyWarehouseLimit(e.target.value)} /></Field>
          <Field label="الحد الأقصى للخزائن لكل فرع"><input type="number" min={1} value={companySafeLimit} onChange={(e) => setCompanySafeLimit(e.target.value)} /></Field>
          <Field label="اسم المستخدم للمدير الأول"><input dir="ltr" minLength={3} value={adminUsername} onChange={(e) => setAdminUsername(e.target.value)} required /></Field>
          <Field label="اسم المدير الأول"><input value={adminFullName} onChange={(e) => setAdminFullName(e.target.value)} required /></Field>
          <Field label="كلمة مرور المدير"><input type="password" minLength={8} value={adminPassword} onChange={(e) => setAdminPassword(e.target.value)} required /></Field>
        </div>
      </form>
    </div>
  );
}
