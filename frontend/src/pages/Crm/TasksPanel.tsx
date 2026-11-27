/** لوحة المهام المفتوحة في CRM — مرتبة بالاستحقاق مع زر الإتمام (مقسّم من Crm.tsx). */
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { Alert, Empty, Loading } from "../../ui";
import { useNow, type Fetched } from "../../hooks";
import { dtLocal, type CrmTaskOut } from "./shared";

/** المهام المفتوحة — مرتبة بالاستحقاق، وزر الإتمام يعلّم النشاط منجزًا. */
export function CrmTasksPanel({ tasks, onError }: {
  tasks: Fetched<CrmTaskOut[]>;
  onError: (msg: string) => void;
}) {
  const { t } = useI18n();
  const now = useNow();
  return (
    <div className="card card-pad">
      <h3 style={{ margin: "0 0 10px", fontSize: 15 }}>✅ {t("المهام المفتوحة — مرتبة بالاستحقاق")}</h3>
      <Alert>{tasks.error}</Alert>
      {tasks.loading && !tasks.data ? <Loading /> : (tasks.data ?? []).length > 0 ? (
        <div className="table-wrap">
          <table>
            <thead><tr><th>{t("المهمة")}</th><th>{t("القائد")}</th><th className="num">{t("الاستحقاق")}</th><th className="actions" /></tr></thead>
            <tbody>
              {(tasks.data ?? []).map((tk) => {
                const overdue = tk.due_at && new Date(tk.due_at).getTime() < now;
                return (
                  <tr key={tk.id}>
                    <td>{tk.body}</td>
                    <td>{tk.lead_name} <small className="muted" dir="ltr">{tk.lead_code}</small></td>
                    <td className="num" style={overdue ? { color: "#b42318", fontWeight: 700 } : undefined}>
                      {tk.due_at ? dtLocal(tk.due_at) : "—"}
                    </td>
                    <td className="actions">
                      <button className="btn btn-sm" onClick={() => {
                        void (async () => {
                          try {
                            await api.post(`/crm/activities/${tk.id}/complete`);
                            tasks.reload();
                          } catch (err) { onError((err as Error).message); }
                        })();
                      }}>✔ {t("إتمام")}</button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : <Empty>{t("لا مهام مفتوحة — أنشئ مهمة من نشاط القائد بنوع «مهمة» وموعد استحقاق.")}</Empty>}
    </div>
  );
}
