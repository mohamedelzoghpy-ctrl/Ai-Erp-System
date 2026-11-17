import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, qs } from "../api";
import { useI18n } from "../i18n";
import { dateTime } from "../format";
import { useFetch } from "../hooks";
import { Alert, Empty, Loading, PageHeader } from "../ui";

/** صفحة صندوق الإشعارات الكاملة — كل الإشعارات بفلاتر (نوع · مقروء · بحث)
 *  وترقيم، مع تصدير Excel وإجراءات جماعية. جرس الواجهة يعرض آخر 50 فقط —
 *  هذه الصفحة تعرض كل شيء حتى مدة الاحتفاظ. */

interface NotifItem {
  id: number;
  kind: string;
  title: string;
  body: string;
  ref: string | null;
  link: string | null;
  read_at: string | null;
  created_at: string | null;
}
interface NotifBox {
  unread: number;
  total: number;
  items: NotifItem[];
}

const KINDS: { key: string; label: string; icon: string }[] = [
  { key: "", label: "الكل", icon: "📮" },
  { key: "alert", label: "التنبيهات الآلية", icon: "🔔" },
  { key: "ops_digest", label: "الملخص التشغيلي", icon: "📋" },
  { key: "event", label: "أحداث النظام", icon: "⚡" },
];

const PAGE_SIZE = 25;

export default function Notifications() {
  const { t } = useI18n();
  const navigate = useNavigate();
  const [kind, setKind] = useState("");
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);

  const box = useFetch(
    () =>
      api.get<NotifBox>(
        "/notifications" +
          qs({ unread: unreadOnly ? 1 : undefined, kind: kind || undefined, q: search.trim() || undefined, limit: PAGE_SIZE, offset: page * PAGE_SIZE }),
      ),
    `inbox-${kind}-${unreadOnly}-${search.trim()}-${page}`,
  );

  const markRead = (n: NotifItem) => {
    if (n.read_at) return;
    void api.post(`/notifications/${n.id}/read`).then(() => box.reload());
  };
  const openNotif = (n: NotifItem) => {
    markRead(n);
    if (n.link) navigate(n.link);
  };
  const markAll = () => void api.post("/notifications/read-all").then(() => box.reload());
  const clearRead = () => void api.post("/notifications/delete-read").then(() => box.reload());

  if (box.loading) return <Loading />;
  const d = box.data;
  if (!d) return <Alert>{box.error || "—"}</Alert>;

  const pages = Math.max(1, Math.ceil(d.total / PAGE_SIZE));

  return (
    <>
      <PageHeader title={t("صندوق الإشعارات")}>
        <span className="muted" style={{ fontSize: 12 }}>
          {d.unread > 0 ? t(`● ${d.unread} غير مقروء`) : t("كلها مقروءة")}
        </span>
      </PageHeader>
      <Alert>{box.error}</Alert>

      {/* الفلاتر: نوع · مقروءة فقط · بحث */}
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", margin: "10px 0" }}>
        {KINDS.map((k) => (
          <button
            key={k.key}
            className={kind === k.key ? "active" : undefined}
            style={{
              padding: "5px 12px",
              borderRadius: 8,
              border: "1px solid var(--border, #e2e8f0)",
              background: kind === k.key ? "var(--accent, #2563eb)" : undefined,
              color: kind === k.key ? "#fff" : undefined,
              cursor: "pointer",
              fontSize: 13,
            }}
            onClick={() => { setKind(k.key); setPage(0); }}
          >
            {k.icon} {t(k.label)}
          </button>
        ))}
        <label style={{ display: "flex", gap: 5, alignItems: "center", fontSize: 13, cursor: "pointer" }}>
          <input type="checkbox" checked={unreadOnly} onChange={() => { setUnreadOnly((v) => !v); setPage(0); }} />
          {t("غير المقروءة فقط")}
        </label>
        <input
          style={{ padding: "6px 10px", borderRadius: 8, border: "1px solid var(--border, #e2e8f0)", minWidth: 200 }}
          placeholder={t("بحث في العنوان أو التفاصيل…")}
          value={search}
          onChange={(e) => { setSearch(e.target.value); setPage(0); }}
        />
        <div style={{ display: "flex", gap: 8, marginInlineStart: "auto" }}>
          {d.unread > 0 && (
            <button className="linklike" style={{ fontSize: 13 }} onClick={markAll}>{t("تعليم الكل كمقروء")}</button>
          )}
          <button className="linklike" style={{ fontSize: 13 }} onClick={clearRead}>🗑 {t("مسح المقروءة")}</button>
          <button className="linklike" style={{ fontSize: 13 }} onClick={() => void api.download("/notifications/export", "notifications.xlsx")}>
            📊 {t("تصدير Excel")}
          </button>
        </div>
      </div>

      {d.items.length === 0 ? (
        <Empty>{t("لا إشعارات مطابقة — عدّل الفلاتر أو انتظر دورة التنبيهات القادمة.")}</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th style={{ width: 30 }}></th>
                <th>{t("الإشعار")}</th>
                <th style={{ width: 150 }}>{t("التاريخ")}</th>
                <th style={{ width: 110 }}>{t("الحالة")}</th>
              </tr>
            </thead>
            <tbody>
              {d.items.map((n) => (
                <tr key={n.id} style={{ opacity: n.read_at ? 0.65 : 1, cursor: n.link ? "pointer" : undefined }}
                    onClick={() => openNotif(n)}>
                  <td>{n.kind === "alert" ? "🔔" : n.kind === "ops_digest" ? "📋" : "⚡"}</td>
                  <td>
                    <div style={{ fontWeight: n.read_at ? 400 : 700 }}>{n.title}</div>
                    {n.body && <div className="muted" style={{ fontSize: 12, whiteSpace: "pre-line" }}>{n.body}</div>}
                    {n.link && <div style={{ fontSize: 11 }}><span className="linklike">← {t("فتح الصفحة")}</span></div>}
                  </td>
                  <td className="muted" style={{ fontSize: 12 }}>{n.created_at ? dateTime(n.created_at) : "—"}</td>
                  <td>
                    {n.read_at ? (
                      <span className="muted" style={{ fontSize: 12 }}>✓ {t("مقروء")}</span>
                    ) : (
                      <span style={{ fontSize: 12, color: "var(--accent, #2563eb)", fontWeight: 700 }}>● {t("جديد")}</span>
                    )}
                    <button
                      className="linklike"
                      style={{ fontSize: 11, marginInlineStart: 8, opacity: 0.6 }}
                      title={t("حذف")}
                      onClick={(e) => { e.stopPropagation(); void api.del(`/notifications/${n.id}`).then(() => box.reload()); }}
                    >
                      🗑
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div style={{ display: "flex", gap: 10, alignItems: "center", justifyContent: "center", margin: "14px 0" }}>
        <button disabled={page === 0} onClick={() => setPage((p) => p - 1)}>‹</button>
        <span className="muted" style={{ fontSize: 13 }}>
          {t(`صفحة ${page + 1} من ${pages}`)} · {t(`الإجمالي: ${d.total}`)}
        </span>
        <button disabled={page + 1 >= pages} onClick={() => setPage((p) => p + 1)}>›</button>
      </div>
    </>
  );
}
