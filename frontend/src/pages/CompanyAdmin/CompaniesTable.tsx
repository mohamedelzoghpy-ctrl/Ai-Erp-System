/** جدول الشركات المسجلة (لمنصة المورّد) — اختيار الشركة وتجديد الرخصة وتعديلها (مقسّم من CompanyAdmin.tsx). */
import { useState, type FormEvent } from "react";
import { api } from "../../api";
import type { Fetched } from "../../hooks";
import type { Company } from "../../types";
import { ActiveBadge, Alert, Empty, Field, Loading, Modal } from "../../ui";

/** الشركات المسجلة: اختيار شركة للعرض، وتجديد الرخصة بكلمة سر المورّد، وتعديل بيانات الشركة ومديرها. */
export function CompaniesTable({ companies, companyAdmins, selectedCompany, selectCompany, error, busy, run }: {
  companies: Fetched<Company[]>;
  companyAdmins: Record<number, string>;
  selectedCompany: number | null;
  selectCompany: (companyId: number) => void;
  error: string | null;
  busy: boolean;
  run: <T>(fn: () => Promise<T>) => Promise<T | undefined>;
}) {
  // رخصة الاستخدام: التجديد عبر نافذة تطلب كلمة سر المورّد (LICENSE_RENEWAL_PASSWORD على الخادم).
  const [renewing, setRenewing] = useState<{ id: number; name: string; until: string } | null>(null);
  const [renewDate, setRenewDate] = useState("");
  const [renewPwd, setRenewPwd] = useState("");
  const [licenseMsg, setLicenseMsg] = useState<string | null>(null);
  const renewLicense = async (e: FormEvent) => {
    e.preventDefault();
    if (!renewing) return;
    await run(async () => {
      await api.put(`/platform/companies/${renewing.id}/license`, { license_until: renewDate || null, license_password: renewPwd });
      await companies.reload();
      setRenewing(null);
      setRenewPwd("");
      setLicenseMsg(renewDate ? `✅ رخصة «${renewing.name}» حُدّثت حتى ${renewDate}` : `✅ أُلغي قيد الرخصة على «${renewing.name}» (غير مقيّد)`);
    });
  };
  const licenseDaysLeft = (until: string) => Math.ceil((new Date(until).getTime() - new Date().setHours(0, 0, 0, 0)) / 86400000);
  const [editingCompany, setEditingCompany] = useState<Company | null>(null);
  const [editName, setEditName] = useState("");
  const [editLimit, setEditLimit] = useState("");
  const [editSafeLimit, setEditSafeLimit] = useState("");
  const [editBranchLimit, setEditBranchLimit] = useState("");
  const [editActive, setEditActive] = useState(true);
  const [editAdminName, setEditAdminName] = useState("");
  const [editAdminPassword, setEditAdminPassword] = useState("");
  const saveCompany = () => {
    if (!editingCompany) return;
    void run(async () => {
      await api.patch(`/platform/companies/${editingCompany.id}`, {
        name: editName.trim() || undefined,
        max_warehouses_per_branch: editLimit.trim() ? Number(editLimit) : null,
        max_safes_per_branch: editSafeLimit.trim() ? Number(editSafeLimit) : null,
        max_branches: editBranchLimit.trim() ? Number(editBranchLimit) : null,
        is_active: editActive,
      });
      const adminPayload: Record<string, unknown> = {};
      if (editAdminName.trim()) adminPayload.full_name = editAdminName.trim();
      if (editAdminPassword.trim()) adminPayload.password = editAdminPassword.trim();
      if (Object.keys(adminPayload).length) {
        await api.patch(`/platform/companies/${editingCompany.id}/admin`, adminPayload);
      }
      setEditingCompany(null);
      companies.reload();
    });
  };
  return (
    <>
      <div className="card table-wrap" style={{ marginBottom: 16 }}>
        <h2 style={{ padding: 16 }}>الشركات المسجلة</h2>
        {licenseMsg && <div style={{ padding: "0 16px 12px" }}><Alert kind="info">{licenseMsg}</Alert></div>}
        {error && <div style={{ padding: "0 16px 12px" }}><Alert kind="error">{error}</Alert></div>}
        {companies.loading && !companies.data ? <Loading /> : companies.data?.length ? (
          <table>
            <thead><tr><th>الشركة</th><th>اسم المدير الأول</th><th>حد المخازن لكل فرع</th><th>حد الخزائن لكل فرع</th><th>حد الفروع</th><th>رخصة الاستخدام</th><th>الحالة</th></tr></thead>
            <tbody>{companies.data.map((item) => (
              <tr
                key={item.id}
                onClick={() => selectCompany(item.id)}
                style={{
                  cursor: "pointer",
                  background: selectedCompany === item.id ? "rgba(37, 99, 235, 0.08)" : undefined,
                }}
              >
                <td>
                  <strong>{item.name}</strong>
                  {selectedCompany === item.id && (
                    <span style={{ marginInlineStart: 8, fontSize: 12, color: "var(--primary)", fontWeight: "bold" }}>
                      (المحددة)
                    </span>
                  )}
                </td><td dir="ltr">{companyAdmins[item.id] || "—"}</td>
                <td>{item.max_warehouses_per_branch ?? "غير محدود"}</td><td>{item.max_safes_per_branch ?? "غير محدود"}</td><td>{item.max_branches ?? "غير محدود"}</td>
                <td onClick={(e) => e.stopPropagation()}>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => {
                      setLicenseMsg(null);
                      setRenewPwd("");
                      setRenewDate(item.license_until ?? "");
                      setRenewing({ id: item.id, name: item.name, until: item.license_until ?? "" });
                    }}
                  >
                    🔑 تجديد
                  </button>
                  {item.license_until && (() => {
                    const d = licenseDaysLeft(item.license_until);
                    return (
                      <small style={{ display: "block", fontSize: 11, marginTop: 2, color: d < 0 ? "var(--danger)" : d <= 30 ? "var(--warn)" : "var(--ok)", fontWeight: 600 }}>
                        {d < 0 ? `⛔ منتهية منذ ${Math.abs(d)} يوم` : d === 0 ? "تنتهي اليوم" : `متبقي ${d} يوم`}
                      </small>
                    );
                  })()}
                </td>
                <td><ActiveBadge active={item.is_active} /> <button className="btn-edit" style={{ marginInlineStart: 8 }} onClick={(e) => { e.stopPropagation(); setEditingCompany(item); setEditName(item.name); setEditLimit(item.max_warehouses_per_branch ? String(item.max_warehouses_per_branch) : ""); setEditSafeLimit(item.max_safes_per_branch ? String(item.max_safes_per_branch) : ""); setEditBranchLimit(item.max_branches ? String(item.max_branches) : ""); setEditActive(item.is_active); setEditAdminName(""); setEditAdminPassword(""); void api.get<{ full_name: string | null }>(`/platform/companies/${item.id}/admin`).then((u) => setEditAdminName(u.full_name || "")).catch(() => {}); }}>تعديل</button></td>
              </tr>
            ))}</tbody>
          </table>
        ) : <Empty>لا توجد شركات.</Empty>}
      </div>

      {renewing && (
        <Modal title={`🔑 تجديد رخصة — ${renewing.name}`} onClose={() => setRenewing(null)}>
          <form onSubmit={renewLicense}>
            {error && <Alert kind="error">{error}</Alert>}
            <Field label="تاريخ انتهاء الرخصة الجديد" hint="فارغ = إلغاء القيد (غير مقيّد)">
              <input type="date" dir="ltr" value={renewDate} onChange={(e) => setRenewDate(e.target.value)} />
            </Field>
            <Field label="كلمة سر التجديد (سر المورّد)" hint="كلمة السر المخصصة لتجديد الرخص — تُضبط على الخادم فقط">
              <input
                type="password"
                dir="ltr"
                autoComplete="off"
                placeholder="كلمة سر التجديد"
                value={renewPwd}
                onChange={(e) => setRenewPwd(e.target.value)}
                required
              />
            </Field>
            <div className="form-actions">
              <button type="submit" className="btn btn-primary" disabled={busy}>تأكيد التجديد</button>
              <button type="button" className="btn" onClick={() => setRenewing(null)}>إلغاء</button>
            </div>
          </form>
        </Modal>
      )}

      {editingCompany && (
        <Modal title={`تعديل شركة — ${editingCompany.name}`} onClose={() => setEditingCompany(null)}>
          <form onSubmit={(e) => {
            e.preventDefault();
            saveCompany();
          }} className="form-grid">
            <Field label="اسم الشركة"><input value={editName} onChange={(e) => setEditName(e.target.value)} required /></Field>
            <Field label="الحد الأقصى للمخازن لكل فرع"><input type="number" min={1} value={editLimit} onChange={(e) => setEditLimit(e.target.value)} /></Field>
            <Field label="الحد الأقصى للخزائن لكل فرع"><input type="number" min={1} value={editSafeLimit} onChange={(e) => setEditSafeLimit(e.target.value)} /></Field>
            <Field label="الحد الأقصى لعدد الفروع"><input type="number" min={1} value={editBranchLimit} onChange={(e) => setEditBranchLimit(e.target.value)} placeholder="غير محدود" /></Field>
            <Field label="الحالة">
              <select value={editActive ? "1" : "0"} onChange={(e) => setEditActive(e.target.value === "1")}>
                <option value="1">active</option>
                <option value="0">inactive</option>
              </select>
            </Field>
            <Field label="اسم المدير (الاسم الكامل)"><input value={editAdminName} onChange={(e) => setEditAdminName(e.target.value)} /></Field>
            <Field label="كلمة مرور المدير (جديدة)" hint="اتركها فارغًا للإبقاء على الحالية"><input type="password" minLength={8} value={editAdminPassword} onChange={(e) => setEditAdminPassword(e.target.value)} /></Field>
            <button type="submit" className="btn btn-primary" disabled={busy}>حفظ التعديلات</button>
          </form>
        </Modal>
      )}
    </>
  );
}
