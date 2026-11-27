import { useNavigate } from "react-router-dom";
import { toast } from "../toast";
import { useAuth } from "../auth";
import { api } from "../api";
import { useFetch } from "../hooks";
import { useI18n } from "../i18n";
import type { Company } from "../types";
import { ActiveBadge, Alert, Empty, Loading, PageHeader } from "../ui";

export default function SwitchCompany() {
  const { t } = useI18n();
  const { isPlatformAdmin } = useAuth();
  const navigate = useNavigate();
  const companies = useFetch(
    () => (isPlatformAdmin ? api.get<Company[]>("/platform/companies") : api.get<Company[]>("/auth/companies")),
    "switch-companies",
  );

  const switchTo = async (id: number) => {
    try {
      await api.post("/auth/switch-company", { company_id: id });
      void navigate(0);
    } catch (e) {
      toast((e as Error).message, "error");
    }
  };

  return (
    <>
      <PageHeader title={t("اختيار الشركة")} />
      <Alert>{companies.error}</Alert>
      {companies.loading && !companies.data ? <Loading /> : companies.data?.length ? (
        <div className="card table-wrap">
          <table>
            <thead><tr><th>{t("الشركة")}</th><th>{t("الرمز")}</th><th>{t("الحالة")}</th><th /></tr></thead>
            <tbody>{companies.data.map((c) => (
              <tr key={c.id}>
                <td>{c.name}</td><td dir="ltr">{c.code}</td><td><ActiveBadge active={c.is_active} /></td>
                <td className="actions">
                  <button className="btn btn-sm btn-primary" onClick={() => void switchTo(c.id)}>{t("اختيار")}</button>
                </td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      ) : <Empty>{t("لا توجد شركات.")}</Empty>}
      <button className="btn" onClick={() => navigate(-1)} style={{ marginTop: 12 }}>{t("رجوع")}</button>
    </>
  );
}
