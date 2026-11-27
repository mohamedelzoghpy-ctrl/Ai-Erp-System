/** بطاقة المستخدمين — إضافة موظف وجدولهم ونافذة تعديل الموظف (مقسّم من CompanyAdmin.tsx). */
import { useState, type FormEvent } from "react";
import { api } from "../../api";
import { toast } from "../../toast";
import type { Fetched } from "../../hooks";
import type { Branch, Company, Department, Role, User } from "../../types";
import { ActiveBadge, Alert, Empty, Field, Modal } from "../../ui";

/** المستخدمون: إضافة موظف بقسم ودور ونطاق فروع، وتعديل الموظف من نافذة مستقلة. */
export function EmployeesCard({ branches, currentDepartments, currentEmployees, isAdmin, busy, currentCompany, run }: {
  branches: Fetched<Branch[]>;
  currentDepartments: Fetched<Department[]>;
  currentEmployees: Fetched<User[]>;
  isAdmin: boolean;
  busy: boolean;
  currentCompany: Fetched<Company>;
  run: <T>(fn: () => Promise<T>) => Promise<T | undefined>;
}) {
  const [newEmployeeUsername, setNewEmployeeUsername] = useState("");
  const [newEmployeeName, setNewEmployeeName] = useState("");
  const [newEmployeePassword, setNewEmployeePassword] = useState("");
  const [newEmployeeRole, setNewEmployeeRole] = useState<Role>("staff");
  const [newEmployeeDepartment, setNewEmployeeDepartment] = useState("");
  const [newEmployeeAllBranches, setNewEmployeeAllBranches] = useState(true);
  const [newEmployeeBranches, setNewEmployeeBranches] = useState<number[]>([]);
  const [editingEmployee, setEditingEmployee] = useState<User | null>(null);
  const [employeeDepartment, setEmployeeDepartment] = useState("");
  const [employeeAllBranches, setEmployeeAllBranches] = useState(false);
  const [employeeBranches, setEmployeeBranches] = useState<number[]>([]);
  const [employeeRole, setEmployeeRole] = useState<Role>("staff");
  const [employeeActive, setEmployeeActive] = useState(true);
  const [employeePassword, setEmployeePassword] = useState("");
  const [employeeWarehouseIds, setEmployeeWarehouseIds] = useState<number[]>([]);

  const addCompanyEmployee = (e: FormEvent) => {
    e.preventDefault();
    if (newEmployeeRole === "staff" && !newEmployeeAllBranches && newEmployeeBranches.length === 0) return;
    void run(async () => {
      const created = await api.post<User>("/company/employees", {
        username: newEmployeeUsername.trim(),
        full_name: newEmployeeName.trim() || null,
        password: newEmployeePassword,
        role: newEmployeeRole,
        department_id: newEmployeeDepartment ? Number(newEmployeeDepartment) : null,
        all_branches: newEmployeeRole === "staff" ? newEmployeeAllBranches : false,
        branch_ids: newEmployeeRole === "staff" && !newEmployeeAllBranches ? newEmployeeBranches : [],
        warehouse_ids: [],
      });
      setNewEmployeeUsername("");
      setNewEmployeeName("");
      setNewEmployeePassword("");
      setNewEmployeeDepartment("");
      setNewEmployeeBranches([]);
      currentEmployees.reload();
      toast(`تم إنشاء الموظف. رمز الموظف واسم الدخول: ${created.employee_code || created.username}`);
    });
  };

  const openEmployeeEditor = (employee: User) => {
    setEditingEmployee(employee);
    setEmployeeDepartment(String(employee.department_id ?? ""));
    setEmployeeAllBranches(employee.all_branches ?? false);
    setEmployeeBranches(employee.branch_ids ?? []);
    setEmployeeRole(employee.role);
    setEmployeeActive(employee.is_active);
    setEmployeePassword("");
    setEmployeeWarehouseIds(employee.warehouse_ids ?? []);
  };

  const saveCompanyEmployee = (e: FormEvent) => {
    e.preventDefault();
    if (!editingEmployee) return;
    void run(async () => {
      const payload: Record<string, unknown> = {
        full_name: editingEmployee.full_name,
        department_id: employeeDepartment ? Number(employeeDepartment) : null,
        all_branches: employeeRole === "staff" ? employeeAllBranches : false,
        branch_ids: employeeRole === "staff" && !employeeAllBranches ? employeeBranches : [],
        warehouse_ids: employeeWarehouseIds,
        role: employeeRole,
        is_active: employeeActive,
      };
      if (employeePassword) payload.password = employeePassword;
      await api.patch(`/company/employees/${editingEmployee.id}`, payload);
      setEditingEmployee(null);
      currentEmployees.reload();
    });
  };

  return (
    <>
      <div className="card" style={{ padding: 20, marginBottom: 16 }}>
        <h2>المستخدمون</h2>
        <form onSubmit={addCompanyEmployee} className="form-grid" style={{ marginBottom: 14 }}>
          <Field label="اسم المستخدم / الدخول"><input dir="ltr" minLength={3} value={newEmployeeUsername} onChange={(event) => setNewEmployeeUsername(event.target.value)} required /></Field>
          <Field label="الاسم الكامل"><input value={newEmployeeName} onChange={(event) => setNewEmployeeName(event.target.value)} /></Field>
          <Field label="كلمة المرور"><input type="password" minLength={8} value={newEmployeePassword} onChange={(event) => setNewEmployeePassword(event.target.value)} required /></Field>
          <Field label="القسم"><select value={newEmployeeDepartment} onChange={(event) => setNewEmployeeDepartment(event.target.value)}><option value="">— بدون قسم —</option>{(currentDepartments.data ?? []).filter((department) => department.is_active).map((department) => <option key={department.id} value={department.id}>{department.name}</option>)}</select></Field>
          <Field label="صلاحية الفروع"><select value={newEmployeeRole === "staff" && newEmployeeAllBranches ? "all" : "selected"} onChange={(event) => setNewEmployeeAllBranches(event.target.value === "all")}><option value="all">كل الفروع</option><option value="selected">فروع محددة</option></select></Field>
          {newEmployeeRole === "staff" && !newEmployeeAllBranches && <Field label="اختر الفروع">{branches.data?.length ? branches.data.map((branch) => <label className="check" key={branch.id}><input type="checkbox" checked={newEmployeeBranches.includes(branch.id)} onChange={(event) => setNewEmployeeBranches((items) => event.target.checked ? [...items, branch.id] : items.filter((id) => id !== branch.id))} />{branch.name}</label>) : <span className="muted">لا توجد فروع</span>}{newEmployeeBranches.length === 0 && <span className="field-hint low">اختر فرعًا واحدًا على الأقل أو غيّر النطاق إلى كل الفروع.</span>}</Field>}
          <Field label="الدور"><select value={newEmployeeRole} onChange={(event) => setNewEmployeeRole(event.target.value as Role)}><option value="staff">موظف</option>{isAdmin && <><option value="manager">مدير</option><option value="admin">مدير شركة</option></>}</select></Field>
          <button type="submit" className="btn btn-primary" disabled={busy || (newEmployeeRole === "staff" && !newEmployeeAllBranches && newEmployeeBranches.length === 0)}>إضافة مستخدم</button>
        </form>
        {currentEmployees.data?.length ? <div className="table-wrap"><table>
          <thead><tr><th>اسم المستخدم</th><th>كود الموظف</th><th>القسم</th><th>الفروع</th><th>الدور</th><th>الحالة</th><th /></tr></thead>
          <tbody>{currentEmployees.data.map((employee) => <tr key={employee.id}>
            <td dir="ltr">{employee.username}</td><td dir="ltr">{employee.employee_code || "—"}</td><td>{employee.department_name || "—"}</td><td>{employee.all_branches ? "كل الفروع" : `محدد (${employee.branch_ids?.length ?? 0})`}</td><td>{employee.role}</td><td><ActiveBadge active={employee.is_active} /></td><td className="actions"><button className="btn-edit" onClick={() => openEmployeeEditor(employee)}>تعديل</button></td>
          </tr>)}</tbody>
        </table></div> : <Empty>{currentEmployees.loading ? "جارٍ تحميل المستخدمين…" : "لا يوجد مستخدمون مسجلون."}</Empty>}
      </div>

      {editingEmployee && (
        <Modal title={`تعديل مستخدم — ${editingEmployee.username}`} onClose={() => setEditingEmployee(null)}>
          <form onSubmit={saveCompanyEmployee}>
            <Alert>{currentEmployees.error}</Alert>
            <Field label="القسم"><select value={employeeDepartment} onChange={(event) => setEmployeeDepartment(event.target.value)}><option value="">— بدون قسم —</option>{(currentDepartments.data ?? []).filter((department) => department.is_active).map((department) => <option key={department.id} value={department.id}>{department.name}</option>)}</select></Field>
            <Field label="نطاق الفروع"><select value={employeeAllBranches ? "all" : "selected"} onChange={(event) => setEmployeeAllBranches(event.target.value === "all")}><option value="all">كل الفروع</option><option value="selected">فروع محددة</option></select></Field>
            {employeeRole === "staff" && !employeeAllBranches && <Field label="الفروع المسموح بها">{(branches.data ?? []).map((branch) => <label className="check" key={branch.id}><input type="checkbox" checked={employeeBranches.includes(branch.id)} onChange={(event) => setEmployeeBranches((items) => event.target.checked ? [...items, branch.id] : items.filter((id) => id !== branch.id))} />{branch.name}</label>)}</Field>}
            <Field label="الدور"><select value={employeeRole} onChange={(event) => setEmployeeRole(event.target.value as Role)} disabled={editingEmployee.id === currentCompany.data?.id}><option value="staff">موظف</option>{isAdmin && <><option value="manager">مدير</option><option value="admin">مدير شركة</option></>}</select></Field>
            <Field label="الحالة"><select value={employeeActive ? "true" : "false"} onChange={(event) => setEmployeeActive(event.target.value === "true")}><option value="true">active</option><option value="false">inactive</option></select></Field>
            <Field label="كلمة مرور جديدة" hint="اتركها فارغة للإبقاء على الحالية"><input type="password" minLength={8} value={employeePassword} onChange={(event) => setEmployeePassword(event.target.value)} /></Field>
            <div className="form-actions"><button type="submit" className="btn btn-primary" disabled={busy}>حفظ التعديلات</button><button type="button" className="btn" onClick={() => setEditingEmployee(null)}>إلغاء</button></div>
          </form>
        </Modal>
      )}
    </>
  );
}
