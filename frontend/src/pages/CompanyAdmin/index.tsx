/** إدارة الشركة والفروع — غلاف الشاشة: الرخصة والعملات والأقسام والفروع والمخازن والخزائن والبنوك (بعد تقسيم الملف الأصلي). */
import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../api";
import { useAuth } from "../../auth";
import { useAction, useFetch } from "../../hooks";
import type { Branch, Company, Department, User } from "../../types";
import { ActiveBadge, Alert, Empty, Field, Modal, PageHeader } from "../../ui";
import { CompanyLicenseCard } from "./CompanyLicenseCard";
import { CurrenciesCard } from "./CurrenciesCard";
import { AccountingSettingsCard } from "./AccountingSettingsCard";
import { CompanyCreateCard } from "./CompanyCreateCard";
import { CompaniesTable } from "./CompaniesTable";
import { BackupsPanel } from "./BackupsPanel";
import { EmployeesCard } from "./EmployeesCard";

export default function CompanyAdmin({ platform = false, onSaved }: { platform?: boolean; onSaved?: () => void }) {
  const navigate = useNavigate();
  const { isAdmin, isPlatformAdmin } = useAuth();
  const currentCompany = useFetch(() => api.get<Company>("/company"), "current-company");
  const branches = useFetch(() => api.get<Branch[]>("/company/branches"), "company-branches");
  const currentDepartments = useFetch(() => (!platform ? api.get<Department[]>("/company/departments") : Promise.resolve([])), "company-departments");
  const currentEmployees = useFetch(() => (!platform ? api.get<User[]>("/company/employees") : Promise.resolve([])), "company-employees");
  const currentBanks = useFetch(
    () => (!platform ? api.get<{ id: number; name: string; code: string; account_number: string | null; branch_id: number | null; branch_name: string | null; balance: string; is_active: boolean }[]>("/banks") : Promise.resolve([])),
    "current-company-banks",
  );
  const companies = useFetch(
    () => (platform ? api.get<Company[]>("/platform/companies") : Promise.resolve([])),
    `platform-companies-${platform}`,
  );
  const selectCompany = (companyId: number) => {
    setSelectedCompany(companyId);
    void api.get<{ id: number; name: string; code: string; location: string | null; is_active: boolean }[]>(`/platform/companies/${companyId}/branches`).then(setSelBranches).catch(() => setSelBranches([]));
    void api.get<{ id: number; name: string; code: string; branch_id: number; location: string | null; is_active: boolean }[]>(`/platform/companies/${companyId}/warehouses`).then(setSelWarehouses).catch(() => setSelWarehouses([]));
    void api.get<{ id: number; name: string; code: string; branch_id: number; balance: string; is_active: boolean }[]>(`/platform/companies/${companyId}/safes`).then(setSelSafes).catch(() => setSelSafes([]));
    void api.get<Department[]>(`/platform/companies/${companyId}/departments`).then(setSelDepartments).catch(() => setSelDepartments([]));
    void api.get<{ id: number; name: string; code: string; account_number: string | null; branch_id: number | null; branch_name: string | null; balance: string; is_active: boolean }[]>(`/platform/companies/${companyId}/banks`).then(setSelBanks).catch(() => setSelBanks([]));
  };

  const [branchName, setBranchName] = useState("");
  const [branchLocation, setBranchLocation] = useState("");
  const [limit, setLimit] = useState<string | null>(null);
  const [selectedCompany, setSelectedCompany] = useState<number | null>(null);
  const [selDepartments, setSelDepartments] = useState<Department[]>([]);
  const [newDepartmentName, setNewDepartmentName] = useState("");
  const [newDepartmentDescription, setNewDepartmentDescription] = useState("");
  const [editingDepartment, setEditingDepartment] = useState<Department | null>(null);
  const [selBranches, setSelBranches] = useState<{ id: number; name: string; code: string; location: string | null; is_active: boolean }[]>([]);
  const [selWarehouses, setSelWarehouses] = useState<{ id: number; name: string; code: string; branch_id: number; location: string | null; is_active: boolean }[]>([]);
  const [selSafes, setSelSafes] = useState<{ id: number; name: string; code: string; branch_id: number; balance: string; is_active: boolean }[]>([]);
  const [editingSafe, setEditingSafe] = useState<{ id: number; name: string; code: string; branch_id: number; balance: string; is_active: boolean } | null>(null);
  const [selBanks, setSelBanks] = useState<{ id: number; name: string; code: string; account_number: string | null; branch_id: number | null; branch_name: string | null; balance: string; is_active: boolean }[]>([]);
  const [editingBank, setEditingBank] = useState<{ id: number; name: string; code: string; account_number: string | null; branch_id: number | null; branch_name: string | null; balance: string; is_active: boolean } | null>(null);
  const [editingWarehouse, setEditingWarehouse] = useState<{ id: number; name: string; code: string; branch_id: number; location: string | null; is_active: boolean } | null>(null);
  const [allBranches, setAllBranches] = useState<{ company: string; company_id: number; id: number; name: string; code: string; location: string | null; is_active: boolean }[]>([]);
  const [editingBranch, setEditingBranch] = useState<{ company: string; company_id: number; id: number; name: string; code: string; location: string | null; is_active: boolean } | null>(null);
  const [companyAdmins, setCompanyAdmins] = useState<Record<number, string>>({});
  const [newBranchName, setNewBranchName] = useState("");
  const [newBranchLocation, setNewBranchLocation] = useState("");
  const [newWhName, setNewWhName] = useState("");
  const [newWhBranch, setNewWhBranch] = useState<number | null>(null);
  const [newWhLocation, setNewWhLocation] = useState("");
  const [newSafeName, setNewSafeName] = useState("");
  const [newSafeBranch, setNewSafeBranch] = useState<number | null>(null);
  const [newBankName, setNewBankName] = useState("");
  const [newBankAccount, setNewBankAccount] = useState("");
  const [newBankOpeningBalance, setNewBankOpeningBalance] = useState("0");
  const [newBankBranch, setNewBankBranch] = useState(""); // "" = الشركة ككل
  useEffect(() => {
    if (!platform || !companies.data?.length) return;
    let cancelled = false;
    void (async () => {
      const out: { company: string; company_id: number; id: number; name: string; code: string; location: string | null; is_active: boolean }[] = [];
      const admins: Record<number, string> = {};
      for (const c of companies.data ?? []) {
        try {
          const bs = await api.get<{ id: number; name: string; code: string; location: string | null; is_active: boolean }[]>(`/platform/companies/${c.id}/branches`);
          for (const b of bs) out.push({ company: c.name, company_id: c.id, ...b });
        } catch { /* ignore */ }
        try {
          const u = await api.get<{ username: string; full_name: string | null }>(`/platform/companies/${c.id}/admin`);
          admins[c.id] = u.full_name?.trim() || u.username;
        } catch { /* ignore */ }
      }
      if (!cancelled) { setAllBranches(out); setCompanyAdmins(admins); }
    })();
    return () => { cancelled = true; };
  }, [platform, companies.data]);
  useEffect(() => {
    if (!platform) return;
    if (selectedCompany === null) {
      if (currentCompany.data?.id) {
        selectCompany(currentCompany.data.id);
      } else if (companies.data && companies.data.length > 0) {
        selectCompany(companies.data[0].id);
      }
    }
  }, [platform, currentCompany.data, companies.data, selectedCompany]);

  const { busy, error, run } = useAction();

  const deleteBranch = (branch: { company: string; company_id: number; id: number; name: string }) => {
    if (!window.confirm(`هل تريد حذف الفرع «${branch.name}»؟`)) return;
    void run(async () => {
      await api.del(`/platform/companies/${branch.company_id}/branches/${branch.id}`);
      setAllBranches((current) => current.filter((item) => item.id !== branch.id || item.company_id !== branch.company_id));
      if (selectedCompany === branch.company_id) selectCompany(branch.company_id);
    });
  };

  const saveBranch = (e: FormEvent) => {
    e.preventDefault();
    if (!editingBranch) return;
    void run(async () => {
      await api.patch(`/platform/companies/${editingBranch.company_id}/branches/${editingBranch.id}`, {
        name: editingBranch.name.trim(),
        code: editingBranch.code.trim() || undefined,
        location: editingBranch.location,
        is_active: editingBranch.is_active,
      });
      const companyId = editingBranch.company_id;
      setEditingBranch(null);
      const updated = await api.get<{ id: number; name: string; code: string; location: string | null; is_active: boolean }[]>(`/platform/companies/${companyId}/branches`);
      const companyName = companies.data?.find((item) => item.id === companyId)?.name ?? "";
      setAllBranches((current) => [
        ...current.filter((branch) => branch.company_id !== companyId),
        ...updated.map((branch) => ({ ...branch, company: companyName, company_id: companyId })),
      ]);
      if (selectedCompany === companyId) selectCompany(companyId);
    });
  };

  const saveSettings = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      await api.patch("/company", {
        max_warehouses_per_branch: limit?.trim() ? Number(limit) : null,
      });
      setLimit(null);
      currentCompany.reload();
      onSaved?.();
      void navigate("/");
    });
  };

  const addBranch = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      await api.post("/company/branches", { name: branchName.trim(), location: branchLocation.trim() || null });
      setBranchName("");
      setBranchLocation("");
      branches.reload();
    });
  };

  const addSelBranch = (e: FormEvent) => {
    e.preventDefault();
    if (!selectedCompany) return;
    void run(async () => {
      await api.post(`/platform/companies/${selectedCompany}/branches`, { name: newBranchName.trim(), location: newBranchLocation.trim() || null });
      setNewBranchName("");
      setNewBranchLocation("");
      selectCompany(selectedCompany);
    });
  };

  const addSelWarehouse = (e: FormEvent) => {
    e.preventDefault();
    if (!selectedCompany) return;
    void run(async () => {
      await api.post(`/platform/companies/${selectedCompany}/warehouses`, { name: newWhName.trim(), branch_id: newWhBranch, location: newWhLocation.trim() || null });
      setNewWhName(""); setNewWhBranch(null); setNewWhLocation("");
      selectCompany(selectedCompany);
    });
  };

  const addDepartment = (e: FormEvent) => {
    e.preventDefault();
    if (platform ? selectedCompany === null : !isAdmin || !currentCompany.data?.id) return;
    void run(async () => {
      const path = platform ? `/platform/companies/${selectedCompany}/departments` : "/company/departments";
      const created = await api.post<Department>(path, {
        name: newDepartmentName.trim(),
        description: newDepartmentDescription.trim() || null,
      });
      setNewDepartmentName("");
      setNewDepartmentDescription("");
      if (platform) setSelDepartments((items) => [...items, created].sort((a, b) => a.name.localeCompare(b.name)));
      else currentDepartments.reload();
    });
  };

  const saveDepartment = (e: FormEvent) => {
    e.preventDefault();
    if (!editingDepartment) return;
    void run(async () => {
      const base = platform ? `/platform/companies/${selectedCompany}/departments` : "/company/departments";
      const saved = await api.patch<Department>(`${base}/${editingDepartment.id}`, {
        name: editingDepartment.name.trim(),
        code: editingDepartment.code.trim() || undefined,
        description: editingDepartment.description?.trim() || null,
        is_active: editingDepartment.is_active,
      });
      setEditingDepartment(null);
      if (platform) setSelDepartments((items) => items.map((item) => item.id === saved.id ? saved : item));
      else currentDepartments.reload();
    });
  };

  const deleteDepartment = (department: Department) => {
    if (!window.confirm(`حذف القسم «${department.name}»؟`)) return;
    void run(async () => {
      if (platform) {
        await api.del(`/platform/companies/${selectedCompany}/departments/${department.id}`);
        setSelDepartments((items) => items.filter((item) => item.id !== department.id));
      } else {
        await api.del(`/company/departments/${department.id}`);
        currentDepartments.reload();
      }
    });
  };

  const addSafe = (e: FormEvent) => {
    e.preventDefault();
    if (selectedCompany === null || newSafeBranch === null) return;
    void run(async () => {
      await api.post(`/platform/companies/${selectedCompany}/safes`, { name: newSafeName.trim(), branch_id: newSafeBranch });
      setNewSafeName("");
      setNewSafeBranch(null);
      void api.get<{ id: number; name: string; code: string; branch_id: number; balance: string; is_active: boolean }[]>(`/platform/companies/${selectedCompany}/safes`).then(setSelSafes).catch(() => setSelSafes([]));
    });
  };

  const saveSafe = (e: FormEvent) => {
    e.preventDefault();
    if (selectedCompany === null || !editingSafe) return;
    void run(async () => {
      await api.patch(`/platform/companies/${selectedCompany}/safes/${editingSafe.id}`, {
        name: editingSafe.name.trim(),
        code: editingSafe.code.trim() || undefined,
        branch_id: editingSafe.branch_id,
        is_active: editingSafe.is_active,
      });
      setEditingSafe(null);
      const refreshed = await api.get<{ id: number; name: string; code: string; branch_id: number; balance: string; is_active: boolean }[]>(`/platform/companies/${selectedCompany}/safes`);
      setSelSafes(refreshed);
    });
  };

  const addBank = (e: FormEvent) => {
    e.preventDefault();
    if (selectedCompany === null) return;
    void run(async () => {
      await api.post(`/platform/companies/${selectedCompany}/banks`, {
        name: newBankName.trim(),
        account_number: newBankAccount.trim() || null,
        opening_balance: Number(newBankOpeningBalance) || 0,
        branch_id: newBankBranch === "" ? null : Number(newBankBranch),
      });
      setNewBankName("");
      setNewBankAccount("");
      setNewBankOpeningBalance("0");
      setNewBankBranch("");
      void api.get<{ id: number; name: string; code: string; account_number: string | null; branch_id: number | null; branch_name: string | null; balance: string; is_active: boolean }[]>(`/platform/companies/${selectedCompany}/banks`).then(setSelBanks).catch(() => setSelBanks([]));
    });
  };

  const addCurrentBank = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      await api.post("/banks", {
        name: newBankName.trim(),
        account_number: newBankAccount.trim() || null,
        opening_balance: Number(newBankOpeningBalance) || 0,
        branch_id: newBankBranch === "" ? null : Number(newBankBranch),
      });
      setNewBankName("");
      setNewBankAccount("");
      setNewBankOpeningBalance("0");
      setNewBankBranch("");
      currentBanks.reload();
    });
  };

  const saveBank = (e: FormEvent) => {
    e.preventDefault();
    if (!editingBank) return;
    void run(async () => {
      if (selectedCompany !== null) {
        await api.patch(`/platform/companies/${selectedCompany}/banks/${editingBank.id}`, {
          name: editingBank.name.trim(),
          code: editingBank.code.trim() || undefined,
          account_number: editingBank.account_number?.trim() || null,
          is_active: editingBank.is_active,
        });
        const refreshed = await api.get<{ id: number; name: string; code: string; account_number: string | null; branch_id: number | null; branch_name: string | null; balance: string; is_active: boolean }[]>(`/platform/companies/${selectedCompany}/banks`);
        setSelBanks(refreshed);
      } else {
        await api.patch(`/banks/${editingBank.id}`, {
          name: editingBank.name.trim(),
          code: editingBank.code.trim() || undefined,
          account_number: editingBank.account_number?.trim() || null,
          is_active: editingBank.is_active,
        });
        currentBanks.reload();
      }
      setEditingBank(null);
    });
  };

  const deleteBank = (bank: { id: number; name: string }) => {
    if (selectedCompany === null || !window.confirm(`حذف البنك «${bank.name}»؟`)) return;
    void run(async () => {
      await api.del(`/platform/companies/${selectedCompany}/banks/${bank.id}`);
      const refreshed = await api.get<{ id: number; name: string; code: string; account_number: string | null; branch_id: number | null; branch_name: string | null; balance: string; is_active: boolean }[]>(`/platform/companies/${selectedCompany}/banks`);
      setSelBanks(refreshed);
    });
  };

  const saveWarehouse = (e: FormEvent) => {
    e.preventDefault();
    if (!editingWarehouse || selectedCompany === null) return;
    void run(async () => {
      await api.patch(`/platform/companies/${selectedCompany}/warehouses/${editingWarehouse.id}`, {
        name: editingWarehouse.name.trim(),
        code: editingWarehouse.code.trim() || undefined,
        branch_id: editingWarehouse.branch_id,
        location: editingWarehouse.location,
        is_active: editingWarehouse.is_active,
      });
      setEditingWarehouse(null);
      selectCompany(selectedCompany);
    });
  };

  const deleteWarehouse = (warehouse: { id: number; name: string }) => {
    if (selectedCompany === null || !window.confirm(`حذف المخزن «${warehouse.name}»؟`)) return;
    void run(async () => {
      await api.del(`/platform/companies/${selectedCompany}/warehouses/${warehouse.id}`);
      selectCompany(selectedCompany);
    });
  };

  return (
    <div className="company-admin-page">
      <PageHeader title={platform ? "إدارة الشركات" : "الفروع وإعدادات الشركة"} />

      {isPlatformAdmin && <CompanyLicenseCard currentCompany={currentCompany} platform={platform} />}
      <Alert>{error || currentCompany.error || branches.error || companies.error || (!platform ? currentEmployees.error : null)}</Alert>

      {!platform && <CurrenciesCard busy={busy} platform={platform} />}

      {!platform && <AccountingSettingsCard currentCompany={currentCompany} busy={busy} />}

      {platform && <CompanyCreateCard companies={companies} busy={busy} run={run} />}

      {platform && (
        <CompaniesTable
          companies={companies}
          companyAdmins={companyAdmins}
          selectedCompany={selectedCompany}
          selectCompany={selectCompany}
          error={error}
          busy={busy}
          run={run}
        />
      )}

      {!platform && (
        <>
          <div className="card" style={{ padding: 20, marginBottom: 16 }}>
            <h2>{currentCompany.data?.name || "الشركة الحالية"}</h2>
            <p className="muted">
              {currentCompany.data
                ? `الرمز: ${currentCompany.data.code} · ${currentCompany.data.max_warehouses_per_branch ? `الحد ${currentCompany.data.max_warehouses_per_branch} مخازن لكل فرع` : "عدد المخازن لكل فرع غير محدود"}`
                : ""}
            </p>
            {isAdmin && (
              <form onSubmit={saveSettings}>
                <Field label="الحد الأقصى للمخازن في كل فرع">
                  <input
                    type="number"
                    min={1}
                    value={limit ?? String(currentCompany.data?.max_warehouses_per_branch ?? "")}
                    onChange={(e) => setLimit(e.target.value)}
                  />
                </Field>
                <button type="submit" className="btn btn-primary" disabled={busy}>حفظ الإعدادات</button>
              </form>
            )}
          </div>

          <div className="card" style={{ padding: 20, marginBottom: 16 }}>
            <h2>أقسام الشركة</h2>
            {isAdmin && <form onSubmit={addDepartment} className="form-grid" style={{ marginBottom: 14 }}>
              <Field label="اسم القسم" hint="مثال: الحسابات، المبيعات، الموارد البشرية"><input value={newDepartmentName} onChange={(event) => setNewDepartmentName(event.target.value)} required /></Field>
              <Field label="وصف القسم"><input value={newDepartmentDescription} onChange={(event) => setNewDepartmentDescription(event.target.value)} placeholder="اختياري" /></Field>
              <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "جارٍ الحفظ…" : "إضافة قسم"}</button>
            </form>}
            {currentDepartments.data?.length ? <div className="table-wrap"><table>
              <thead><tr><th>اسم القسم</th><th>الوصف</th><th>الحالة</th><th>الرمز</th><th /></tr></thead>
              <tbody>{(currentDepartments.data ?? []).map((department) => <tr key={department.id}>
                <td>{department.name}</td><td>{department.description || "—"}</td><td><ActiveBadge active={department.is_active} /></td><td dir="ltr">{department.code}</td>
                <td className="actions">{isAdmin && <><button className="btn-edit" onClick={() => setEditingDepartment({ ...department })}>تعديل</button><button className="btn-delete" onClick={() => deleteDepartment(department)}>حذف</button></>}</td>
              </tr>)}</tbody>
            </table></div> : <Empty>لا توجد أقسام مسجلة لهذه الشركة.</Empty>}
          </div>

          <EmployeesCard
            branches={branches}
            currentDepartments={currentDepartments}
            currentEmployees={currentEmployees}
            isAdmin={isAdmin}
            busy={busy}
            currentCompany={currentCompany}
            run={run}
          />

          <div className="card" style={{ padding: 20, marginBottom: 16 }}>
            <h2>إضافة فرع</h2>
            <form onSubmit={addBranch} className="company-admin-form branch-form-button-first">
              <button type="submit" className="btn btn-primary" disabled={busy}>إضافة فرع</button>
              <div className="form-grid">
                <Field label="اسم الفرع" hint="رمز الفرع سيُنشأ تلقائيًا عند الحفظ"><input value={branchName} onChange={(e) => setBranchName(e.target.value)} required /></Field>
                <Field label="عنوان الفرع"><input value={branchLocation} onChange={(e) => setBranchLocation(e.target.value)} placeholder="اختياري" /></Field>
              </div>
            </form>
          </div>

          <div className="card" style={{ padding: 20, marginBottom: 16 }}>
            <form onSubmit={addCurrentBank} className="form-grid warehouse-create-form">
              <button type="submit" className="warehouse-add-icon" disabled={busy} aria-label="إضافة بنك" title="إضافة بنك">إضافة بنك</button>
              <Field label="اسم البنك" hint="رمز البنك سيُنشأ تلقائيًا عند الحفظ"><input value={newBankName} onChange={(event) => setNewBankName(event.target.value)} required /></Field>
              <Field label="رقم الحساب"><input dir="ltr" value={newBankAccount} onChange={(event) => setNewBankAccount(event.target.value)} placeholder="اختياري" /></Field>
              <Field label="الرصيد الافتتاحي"><input type="number" step="0.01" value={newBankOpeningBalance} onChange={(event) => setNewBankOpeningBalance(event.target.value)} /></Field>
              <Field label="الفرع" hint="اختياري — اتركه «الشركة ككل»">
                <select value={newBankBranch} onChange={(event) => setNewBankBranch(event.target.value)}>
                  <option value="">الشركة ككل</option>
                  {(branches.data ?? []).filter((branch) => branch.is_active).map((branch) => (
                    <option key={branch.id} value={branch.id}>{branch.name}</option>
                  ))}
                </select>
              </Field>
            </form>
            <h3>البنوك المسجلة</h3>
            {currentBanks.data && currentBanks.data.length > 0 ? (
              <div className="table-wrap" style={{ marginBottom: 12 }}>
                <table>
                  <thead><tr><th>اسم البنك</th><th>الرمز</th><th>رقم الحساب</th><th>الفرع</th><th>الرصيد</th><th>الحالة</th><th /></tr></thead>
                  <tbody>{currentBanks.data.map((b) => (
                    <tr key={b.id}>
                      <td>{b.name}</td>
                      <td dir="ltr">{b.code}</td>
                      <td dir="ltr">{b.account_number || "—"}</td>
                      <td>{b.branch_name || "الشركة ككل"}</td>
                      <td>{b.balance}</td>
                      <td>
                        <ActiveBadge active={b.is_active} />
                      </td>
                      <td className="actions">
                        <button className="btn-edit" onClick={() => setEditingBank({ ...b })}>تعديل</button>
                      </td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            ) : <Empty>لا توجد بنوك مسجلة.</Empty>}
          </div>
        </>
      )}

      {platform && (
        <>
          {selectedCompany && (
              <>
                <form onSubmit={addSelBranch} className="company-admin-form branch-form-button-first" style={{ marginBottom: 16 }}>
                   <button type="submit" className="btn btn-primary" disabled={busy}>إضافة فرع</button>
                   <div className="form-grid">
                     <Field label="اسم الفرع" hint="رمز الفرع سيُنشأ تلقائيًا عند الحفظ"><input value={newBranchName} onChange={(e) => setNewBranchName(e.target.value)} required /></Field>
                     <Field label="عنوان الفرع"><input value={newBranchLocation} onChange={(e) => setNewBranchLocation(e.target.value)} placeholder="اختياري" /></Field>
                   </div>
                 </form>
                 <div className="card table-wrap" style={{ marginBottom: 16 }}>
                   <h2 style={{ padding: 16 }}>الفروع المسجلة</h2>
                   {allBranches.length ? (
                     <table>
                       <thead><tr><th>الشركة</th><th>الاسم</th><th>الرمز</th><th>الموقع</th><th>الحالة</th></tr></thead>
                       <tbody>{allBranches.map((b) => (
                         <tr key={`${b.company}-${b.id}`}><td>{b.company}</td><td>{b.name}</td><td dir="ltr">{b.code}</td><td>{b.location || "—"}</td><td><ActiveBadge active={b.is_active} /><span className="branch-row-actions"><button className="btn-edit" onClick={() => setEditingBranch({ ...b })}>تعديل</button><button className="btn-delete" onClick={() => deleteBranch(b)}>حذف</button></span></td></tr>
                       ))}</tbody>
                     </table>
                   ) : <Empty>لا توجد فروع مسجلة.</Empty>}
                 </div>

                 <div className="card" style={{ padding: 20, marginBottom: 16 }}>
                   <h2>أقسام الشركة</h2>
                   <form onSubmit={addDepartment} className="form-grid" style={{ marginBottom: 14 }}>
                     <Field label="اسم القسم" hint="مثال: الحسابات، المبيعات، الموارد البشرية"><input value={newDepartmentName} onChange={(event) => setNewDepartmentName(event.target.value)} required /></Field>
                     <Field label="وصف القسم"><input value={newDepartmentDescription} onChange={(event) => setNewDepartmentDescription(event.target.value)} placeholder="اختياري" /></Field>
                     <button type="submit" className="btn btn-primary" disabled={busy}>إضافة قسم</button>
                   </form>
                   {selDepartments.length ? <div className="table-wrap"><table>
                     <thead><tr><th>اسم القسم</th><th>الوصف</th><th>الحالة</th><th>الرمز</th><th /></tr></thead>
                     <tbody>{selDepartments.map((department) => <tr key={department.id}>
                       <td>{department.name}</td><td>{department.description || "—"}</td>
                       <td><ActiveBadge active={department.is_active} /></td><td dir="ltr">{department.code}</td>
                       <td className="actions"><button className="btn-edit" onClick={() => setEditingDepartment({ ...department })}>تعديل</button><button className="btn-delete" onClick={() => deleteDepartment(department)}>حذف</button></td>
                     </tr>)}</tbody>
                   </table></div> : <Empty>لا توجد أقسام مسجلة لهذه الشركة.</Empty>}
                 </div>

                 <form onSubmit={addSelWarehouse} className="form-grid warehouse-create-form">
                   <button
                     type="submit"
                     className="warehouse-add-icon"
                     disabled={busy}
                     aria-label="إضافة مخزن"
                     title="إضافة مخزن"
                   >
                     إضافة مخزن
                   </button>
                   <Field label="اسم المخزن" hint="رمز المخزن سيُنشأ تلقائيًا عند الحفظ"><input id="company-warehouse-name" value={newWhName} onChange={(e) => setNewWhName(e.target.value)} required /></Field>
                   <Field label="الفرع">
                     <select value={newWhBranch ?? ""} onChange={(e) => setNewWhBranch(Number(e.target.value) || null)}>
                       <option value="">— اختر فرع —</option>
                       {selBranches.map((b) => (<option key={b.id} value={b.id}>{b.name}</option>))}
                     </select>
                   </Field>
                   <Field label="الموقع"><input value={newWhLocation} onChange={(e) => setNewWhLocation(e.target.value)} /></Field>
                 </form>
                 <h3>المخازن المسجلة</h3>
                 {selWarehouses.length > 0 ? (
                   <div className="table-wrap" style={{ marginBottom: 12 }}>
                     <table>
                       <thead><tr><th>الاسم</th><th>الكود</th><th>الفرع</th><th>الموقع</th><th>الحالة والإجراء</th></tr></thead>
                       <tbody>{selWarehouses.map((w) => (
                         <tr key={w.id}><td>{w.name}</td><td dir="ltr">{w.code}</td><td>{selBranches.find((b) => b.id === w.branch_id)?.name || "—"}</td><td>{w.location || "—"}</td><td><ActiveBadge active={w.is_active} /><span className="branch-row-actions"><button className="btn-edit" onClick={() => setEditingWarehouse({ ...w })}>تعديل</button><button className="btn-delete" onClick={() => deleteWarehouse(w)}>حذف</button></span></td></tr>
                       ))}</tbody>
                     </table>
                   </div>
                 ) : <Empty>لا توجد مخازن.</Empty>}
                <form onSubmit={addSafe} className="form-grid warehouse-create-form">
                  <button type="submit" className="warehouse-add-icon" disabled={busy} aria-label="إضافة خزينة" title="إضافة خزينة">إضافة خزينة</button>
                  <Field label="اسم الخزينة"><input value={newSafeName} onChange={(event) => setNewSafeName(event.target.value)} required /></Field>
                  <Field label="الفرع"><select value={newSafeBranch ?? ""} onChange={(event) => setNewSafeBranch(Number(event.target.value) || null)} required><option value="">اختر الفرع</option>{selBranches.map((branch) => <option key={branch.id} value={branch.id}>{branch.name}</option>)}</select></Field>
                </form>
                <h3>الخزائن المسجلة</h3>
                {selSafes.length > 0 && <div className="table-wrap" style={{ marginBottom: 12 }}><table>
                  <thead><tr><th>اسم الخزينة</th><th>الرمز</th><th>الفرع</th><th>الرصيد</th><th>الحالة</th><th /></tr></thead>
                  <tbody>{selSafes.map((safe) => <tr key={safe.id}><td>{safe.name}</td><td dir="ltr">{safe.code}</td><td>{selBranches.find((branch) => branch.id === safe.branch_id)?.name || "—"}</td><td>{safe.balance}</td><td><ActiveBadge active={safe.is_active} /></td><td className="actions"><button className="btn-edit" onClick={() => setEditingSafe({ ...safe })}>تعديل</button></td></tr>)}</tbody>
                </table></div>}

                <form onSubmit={addBank} className="form-grid warehouse-create-form">
                  <button type="submit" className="warehouse-add-icon" disabled={busy} aria-label="إضافة بنك" title="إضافة بنك">إضافة بنك</button>
                  <Field label="اسم البنك" hint="رمز البنك سيُنشأ تلقائيًا عند الحفظ"><input value={newBankName} onChange={(event) => setNewBankName(event.target.value)} required /></Field>
                  <Field label="رقم الحساب"><input dir="ltr" value={newBankAccount} onChange={(event) => setNewBankAccount(event.target.value)} placeholder="اختياري" /></Field>
                  <Field label="الرصيد الافتتاحي"><input type="number" step="0.01" value={newBankOpeningBalance} onChange={(event) => setNewBankOpeningBalance(event.target.value)} /></Field>
                  <Field label="الفرع" hint="اختياري — اتركه «الشركة ككل»">
                    <select value={newBankBranch} onChange={(event) => setNewBankBranch(event.target.value)}>
                      <option value="">الشركة ككل</option>
                      {selBranches.filter((branch) => branch.is_active).map((branch) => (
                        <option key={branch.id} value={branch.id}>{branch.name}</option>
                      ))}
                    </select>
                  </Field>
                </form>
                <h3>البنوك المسجلة</h3>
                {selBanks.length > 0 ? (
                  <div className="table-wrap" style={{ marginBottom: 12 }}>
                    <table>
                      <thead><tr><th>اسم البنك</th><th>الرمز</th><th>رقم الحساب</th><th>الفرع</th><th>الرصيد</th><th>الحالة</th><th /></tr></thead>
                      <tbody>{selBanks.map((bank) => (
                        <tr key={bank.id}>
                          <td>{bank.name}</td>
                          <td dir="ltr">{bank.code}</td>
                          <td dir="ltr">{bank.account_number || "—"}</td>
                          <td>{bank.branch_name || "الشركة ككل"}</td>
                          <td>{bank.balance}</td>
                          <td>
                            <ActiveBadge active={bank.is_active} />
                          </td>
                          <td className="actions">
                            <button className="btn-edit" onClick={() => setEditingBank({ ...bank })}>تعديل</button>
                            <button className="btn-delete" style={{ marginInlineStart: 6 }} onClick={() => deleteBank(bank)}>حذف</button>
                          </td>
                        </tr>
                      ))}</tbody>
                    </table>
                  </div>
                ) : <Empty>لا توجد بنوك مسجلة.</Empty>}

              </>
            )}

          {platform && <BackupsPanel platform={platform} />}
        </>
      )}

      {editingSafe && (
        <Modal title={`تعديل خزينة — ${editingSafe.name}`}  onClose={() => setEditingSafe(null)}>
          <form onSubmit={saveSafe} className="form-grid">
            <Field label="اسم الخزينة"><input value={editingSafe.name} onChange={(event) => setEditingSafe({ ...editingSafe, name: event.target.value })} required /></Field>
            <Field label="الفرع"><select value={editingSafe.branch_id} onChange={(event) => setEditingSafe({ ...editingSafe, branch_id: Number(event.target.value) })} required>{selBranches.map((branch) => <option key={branch.id} value={branch.id}>{branch.name}</option>)}</select></Field>
            <button type="submit" className="btn btn-primary" disabled={busy}>حفظ التعديلات</button>
          </form>
        </Modal>
      )}

      {editingWarehouse && (
        <Modal title={`تعديل مخزن — ${editingWarehouse.name}`} onClose={() => setEditingWarehouse(null)}>
          <form onSubmit={saveWarehouse} className="form-grid">
            <Field label="اسم المخزن"><input value={editingWarehouse.name} onChange={(event) => setEditingWarehouse({ ...editingWarehouse, name: event.target.value })} required /></Field>
            <Field label="رمز المخزن"><input dir="ltr" value={editingWarehouse.code} onChange={(event) => setEditingWarehouse({ ...editingWarehouse, code: event.target.value })} /></Field>
            <Field label="الفرع"><select value={editingWarehouse.branch_id} onChange={(event) => setEditingWarehouse({ ...editingWarehouse, branch_id: Number(event.target.value) })} required>{selBranches.map((branch) => <option key={branch.id} value={branch.id}>{branch.name}</option>)}</select></Field>
            <Field label="الموقع"><input value={editingWarehouse.location ?? ""} onChange={(event) => setEditingWarehouse({ ...editingWarehouse, location: event.target.value || null })} /></Field>
            <Field label="الحالة"><select value={editingWarehouse.is_active ? "true" : "false"} onChange={(event) => setEditingWarehouse({ ...editingWarehouse, is_active: event.target.value === "true" })}><option value="true">نشط</option><option value="false">متوقف</option></select></Field>
            <button type="submit" className="btn btn-primary" disabled={busy}>حفظ التعديلات</button>
          </form>
        </Modal>
      )}

      {editingBranch && (
        <Modal title={`تعديل فرع — ${editingBranch.name}`} onClose={() => setEditingBranch(null)}>
          <form onSubmit={saveBranch} className="form-grid">
            <Field label="اسم الفرع"><input value={editingBranch.name} onChange={(event) => setEditingBranch({ ...editingBranch, name: event.target.value })} required /></Field>
            <Field label="رمز الفرع"><input dir="ltr" value={editingBranch.code} onChange={(event) => setEditingBranch({ ...editingBranch, code: event.target.value })} placeholder="اتركه فارغًا للتوليد التلقائي" /></Field>
            <Field label="الموقع"><input value={editingBranch.location ?? ""} onChange={(event) => setEditingBranch({ ...editingBranch, location: event.target.value || null })} /></Field>
            <Field label="الحالة"><select value={editingBranch.is_active ? "true" : "false"} onChange={(event) => setEditingBranch({ ...editingBranch, is_active: event.target.value === "true" })}><option value="true">نشط</option><option value="false">متوقف</option></select></Field>
            <button type="submit" className="btn btn-primary" disabled={busy}>حفظ التعديلات</button>
          </form>
        </Modal>
      )}

      {editingBank && (
        <Modal title={`تعديل بنك — ${editingBank.name}`} onClose={() => setEditingBank(null)}>
          <form onSubmit={saveBank} className="form-grid">
            <Field label="اسم البنك"><input value={editingBank.name} onChange={(event) => setEditingBank({ ...editingBank, name: event.target.value })} required /></Field>
            <Field label="رمز البنك"><input dir="ltr" value={editingBank.code} onChange={(event) => setEditingBank({ ...editingBank, code: event.target.value })} /></Field>
            <Field label="رقم الحساب"><input dir="ltr" value={editingBank.account_number ?? ""} onChange={(event) => setEditingBank({ ...editingBank, account_number: event.target.value || null })} /></Field>
            <Field label="الحالة"><select value={editingBank.is_active ? "true" : "false"} onChange={(event) => setEditingBank({ ...editingBank, is_active: event.target.value === "true" })}><option value="true">نشط</option><option value="false">متوقف</option></select></Field>
            <button type="submit" className="btn btn-primary" disabled={busy}>حفظ التعديلات</button>
          </form>
        </Modal>
      )}

      {editingDepartment && (
        <Modal title={`تعديل قسم — ${editingDepartment.name}`} onClose={() => setEditingDepartment(null)}>
          <form onSubmit={saveDepartment} className="form-grid">
            <Field label="اسم القسم"><input value={editingDepartment.name} onChange={(event) => setEditingDepartment({ ...editingDepartment, name: event.target.value })} required /></Field>
            <Field label="الرمز"><input dir="ltr" value={editingDepartment.code} onChange={(event) => setEditingDepartment({ ...editingDepartment, code: event.target.value })} /></Field>
            <Field label="الوصف"><input value={editingDepartment.description ?? ""} onChange={(event) => setEditingDepartment({ ...editingDepartment, description: event.target.value || null })} /></Field>
            <Field label="الحالة"><select value={editingDepartment.is_active ? "true" : "false"} onChange={(event) => setEditingDepartment({ ...editingDepartment, is_active: event.target.value === "true" })}><option value="true">نشط</option><option value="false">متوقف</option></select></Field>
            <button type="submit" className="btn btn-primary" disabled={busy}>حفظ التعديلات</button>
          </form>
        </Modal>
      )}
    </div>
  );
}
