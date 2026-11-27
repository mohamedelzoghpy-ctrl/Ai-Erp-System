import { Link } from "react-router-dom";
import { api } from "../api";
import { useI18n } from "../i18n";
import { money, num } from "../format";
import { useAction, useFetch } from "../hooks";
import { Alert, Empty, Loading, PageHeader } from "../ui";
import { useAuth } from "../auth";

/** صفحة «بانتظار إجراء» الموحدة — تجمع كل ما ينتظر قرار الإدارة في مكان واحد:
 *  أوامر شراء مسودة بانتظار الاستلام · قيود محاسبية بانتظار الاعتماد · حالة الرخصة.
 *  هي صفحة روابط التنبيهات (ops_digest) — كل بند ينقل لصفحته للإجراء المباشر. */

interface PendingBucket {
  count: number;
  items: Record<string, unknown>[];
  link: string;
}
interface LeadBucket {
  count: number;
  items: LeadItem[];
  link: string;
}
interface LeadItem {
  id: number;
  code: string;
  name: string;
  status: string;
  expected: number;
  due: string | null;
  rep: string | null;
}
interface LicenseInfo {
  until: string;
  days_left: number;
  expired: boolean;
  expiring: boolean;
}
interface PendingActions {
  pos: PendingBucket;
  jes: PendingBucket;
  leads: LeadBucket;
  license: LicenseInfo | null;
  total: number;
}

function Kpi({ label, value, sub, tone, to }: { label: string; value: string; sub?: string; tone?: "warn" | "ok"; to?: string }) {
  const color = tone === "warn" ? "var(--danger, #b91c1c)" : tone === "ok" ? "var(--ok, #15803d)" : undefined;
  const body = (
    <div className="card kpi" style={to ? { display: "block", textDecoration: "none", color: "inherit" } : undefined}>
      <div className="label">{label}</div>
      <div className="value" style={color ? { color } : undefined}>{value}</div>
      {sub && <div className="muted" style={{ fontSize: 12 }}>{sub}</div>}
    </div>
  );
  return to ? <Link to={to}>{body}</Link> : body;
}

export default function PendingActions() {
  const { t } = useI18n();
  const { can } = useAuth();
  const act = useAction();
  const q = useFetch(() => api.get<PendingActions>("/reports/pending-actions"), "pending-actions");

  /** إجراء مباشر من اللوحة: استلام أمر شراء / اعتماد قيد — بدون فتح صفحته. */
  const receivePo = (id: number) =>
    void act.run(() => api.post(`/purchase-orders/${id}/receive`)).then(() => q.reload());
  const approveJe = (id: number) =>
    void act.run(() => api.post(`/journal-entries/${id}/approve`)).then(() => q.reload());

  if (q.loading) return <Loading />;
  const d = q.data;
  if (!d) return <Alert>{q.error || "—"}</Alert>;

  const allClear = d.total === 0;

  return (
    <>
      <PageHeader title={t("بانتظار إجراء")}>{null}</PageHeader>
      <Alert>{act.error}</Alert>
      <Alert kind={allClear ? "info" : "error"}>
        {allClear
          ? t("✅ لا يوجد شيء بانتظار إجراء — كل شيء سليم.")
          : t(`⏳ ${d.total} بندًا ينتظر إجراء من الإدارة.`)}
      </Alert>

      <div className="grid kpis" style={{ gridTemplateColumns: "repeat(auto-fit,minmax(220px,1fr))", gap: 12, margin: "12px 0" }}>
        <Kpi
          label={t("أوامر شراء بانتظار الاستلام")}
          value={num(d.pos.count)}
          sub={t("استلمها لترحيل المخزون والتكلفة")}
          tone={d.pos.count > 0 ? "warn" : "ok"}
          to="/purchase-orders"
        />
        <Kpi
          label={t("قيود بانتظار الاعتماد")}
          value={num(d.jes.count)}
          sub={t("اعتمدها لترحيلها في الدفاتر")}
          tone={d.jes.count > 0 ? "warn" : "ok"}
          to="/accounting"
        />
        {d.license && (
          <Kpi
            label={t("رخصة الشركة")}
            value={
              d.license.expired
                ? t("منتهية")
                : t(`تنتهي بعد ${d.license.days_left} يومًا`)
            }
            sub={`${t("حتى")} ${d.license.until}`}
            tone={d.license.expired || d.license.expiring ? "warn" : "ok"}
            to="/company"
          />
        )}
        <Kpi
          label={t("متابعات CRM متأخرة")}
          value={num(d.leads.count)}
          sub={t("تواصل مع العميل المحتمل — موعدها تجاوز")}
          tone={d.leads.count > 0 ? "warn" : "ok"}
          to="/crm"
        />
      </div>

      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit,minmax(340px,1fr))", gap: 12 }}>
        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
            <b>🛒 {t("أوامر شراء مسودة")}</b>
            <Link to="/purchase-orders" className="muted" style={{ fontSize: 12 }}>{t("فتح أوامر الشراء")} ←</Link>
          </div>
          {d.pos.items.length === 0 ? (
            <Empty>{t("لا مسودات — كل الأوامر مستلمة أو ملغاة.")}</Empty>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr><th>#</th><th>{t("المورد")}</th><th>{t("الإجمالي")}</th><th>{t("التاريخ")}</th><th></th></tr>
                </thead>
                <tbody>
                  {d.pos.items.map((p) => (
                    <tr key={p.id as number}>
                      <td><Link to="/purchase-orders">PO-{String(p.id)}</Link></td>
                      <td>{String(p.supplier)}</td>
                      <td>{money(p.total as number)}</td>
                      <td>{String(p.date ?? "—")}</td>
                      <td>
                        {can("purchasing.order.receive") && (
                          <button className="btn btn-sm" onClick={() => receivePo(p.id as number)} title={t("استلام كامل")}>
                            📦 {t("استلام")}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
            <b>📗 {t("قيود بانتظار الاعتماد")}</b>
            <Link to="/accounting" className="muted" style={{ fontSize: 12 }}>{t("فتح المحاسبة")} ←</Link>
          </div>
          {d.jes.items.length === 0 ? (
            <Empty>{t("لا قيود معلقة — الدفاتر مستقرة.")}</Empty>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr><th>#</th><th>{t("البيان")}</th><th>{t("الإجمالي")}</th><th>{t("المنشئ")}</th><th></th></tr>
                </thead>
                <tbody>
                  {d.jes.items.map((j) => (
                    <tr key={j.id as number}>
                      <td><Link to="/accounting">JE-{String(j.id)}</Link></td>
                      <td>{String(j.description).slice(0, 40)}</td>
                      <td>{money(j.total as number)}</td>
                      <td>{String(j.created_by ?? "—")}</td>
                      <td>
                        {can("accounting.journal.approve") && can("accounting.journal.post") && (
                          <button className="btn btn-sm btn-primary" onClick={() => approveJe(j.id as number)} title={t("اعتماد وترحيل")}>
                            ✅ {t("اعتماد")}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
            <b>📞 {t("متابعات CRM متأخرة")}</b>
            <Link to="/crm" className="muted" style={{ fontSize: 12 }}>{t("فتح إدارة العلاقات")} ←</Link>
          </div>
          {d.leads.items.length === 0 ? (
            <Empty>{t("لا متابعات متأخرة — كل المواعيد حديثة.")}</Empty>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr><th>{t("العميل المحتمل")}</th><th>{t("القيمة المتوقعة")}</th><th>{t("الموعد")}</th><th>{t("المندوب")}</th></tr>
                </thead>
                <tbody>
                  {d.leads.items.map((l) => (
                    <tr key={l.id}>
                      <td><Link to="/crm">{l.code} — {l.name}</Link><div className="muted" style={{ fontSize: 11 }}>{t(l.status)}</div></td>
                      <td>{money(l.expected)}</td>
                      <td style={{ color: "var(--danger, #b91c1c)" }}>{String(l.due ?? "—")}</td>
                      <td>{l.rep ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </>
  );
}
