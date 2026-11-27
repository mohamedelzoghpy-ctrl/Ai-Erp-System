import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, qs } from "../api";
import { useAuth } from "../auth";
import { useI18n } from "../i18n";
import { dateTime } from "../format";
import { useFetch } from "../hooks";
import { Alert, Empty, Field, Loading, Modal, PageHeader } from "../ui";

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

/** قناة تنبيهات خارجية: ويبهوك عام أو بوت Telegram (الأسرار تصل مقنّعة). */
interface Channel {
  id: number;
  kind: "webhook" | "telegram";
  name: string;
  url: string;
  chat_id: string | null;
  secret: string | null;
  has_secret: boolean;
  enabled: boolean;
  on_digest: boolean;
  on_alerts: boolean;
  last_status: string | null;
  last_error: string | null;
  last_sent_at: string | null;
  consecutive_failures: number;
  created_at: string | null;
}

const EMPTY_CHANNEL = { kind: "webhook", name: "", url: "", chat_id: "", secret: "", enabled: true, on_digest: true, on_alerts: true };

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
    if (n.link) void navigate(n.link);
  };
  const markAll = () => void api.post("/notifications/read-all").then(() => box.reload());
  const clearRead = () => void api.post("/notifications/delete-read").then(() => box.reload());

  // ---- قنوات التنبيهات الخارجية (Webhook / Telegram) ----
  const { can } = useAuth();
  const canViewChannels = can("admin.company.view");
  const canManageChannels = can("admin.company.update");
  const chans = useFetch(
    () => (canViewChannels ? api.get<{ items: Channel[]; count: number }>("/notification-channels") : Promise.resolve(null)),
    `channels-${canViewChannels}`,
  );
  const [chOpen, setChOpen] = useState(false);
  const [chEditId, setChEditId] = useState<number | null>(null);
  const [chBusy, setChBusy] = useState(false);
  const [chMsg, setChMsg] = useState<{ kind: "error" | "info"; text: string } | null>(null);
  const [chForm, setChForm] = useState({ ...EMPTY_CHANNEL });

  const openAdd = () => { setChEditId(null); setChForm({ ...EMPTY_CHANNEL }); setChMsg(null); setChOpen(true); };
  const openEdit = (ch: Channel) => {
    setChEditId(ch.id);
    setChForm({ kind: ch.kind, name: ch.name, url: ch.url, chat_id: ch.chat_id ?? "", secret: ch.secret ?? "",
                enabled: ch.enabled, on_digest: ch.on_digest, on_alerts: ch.on_alerts });
    setChMsg(null);
    setChOpen(true);
  };
  const saveChannel = async () => {
    setChBusy(true);
    try {
      const body = { ...chForm, chat_id: chForm.chat_id || null, secret: chForm.secret || null };
      if (chEditId) await api.put(`/notification-channels/${chEditId}`, body);
      else await api.post("/notification-channels", body);
      setChOpen(false);
      chans.reload();
      setChMsg({ kind: "info", text: chEditId ? "تم تحديث القناة." : "أُضيفت القناة — اضغط «تجربة» للتأكد من وصول الرسالة." });
    } catch (e) { setChMsg({ kind: "error", text: (e as Error).message }); }
    finally { setChBusy(false); }
  };
  const testChannel = async (ch: Channel) => {
    setChMsg(null);
    try {
      const r = await api.post<{ ok: boolean; error: string | null }>(`/notification-channels/${ch.id}/test`);
      setChMsg(r.ok
        ? { kind: "info", text: `✅ وصلت رسالة التجربة إلى «${ch.name}».` }
        : { kind: "error", text: `فشل الإرسال إلى «${ch.name}»: ${r.error ?? "سبب غير معروف"}` });
      chans.reload();
    } catch (e) { setChMsg({ kind: "error", text: (e as Error).message }); }
  };
  const toggleChannel = async (ch: Channel) => {
    try { await api.put(`/notification-channels/${ch.id}`, { enabled: !ch.enabled }); chans.reload(); }
    catch (e) { setChMsg({ kind: "error", text: (e as Error).message }); }
  };
  const removeChannel = async (ch: Channel) => {
    if (!confirm(`حذف قناة «${ch.name}»؟`)) return;
    try { await api.del(`/notification-channels/${ch.id}`); chans.reload(); setChMsg({ kind: "info", text: "حُذفت القناة." }); }
    catch (e) { setChMsg({ kind: "error", text: (e as Error).message }); }
  };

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

      {/* قنوات التنبيهات الخارجية: Webhook / Telegram */}
      {canViewChannels && (
        <div className="card" style={{ marginTop: 24, padding: 14 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 8 }}>
            <b>📡 {t("قنوات التنبيهات الخارجية")}</b>
            <span className="muted" style={{ fontSize: 12 }}>
              {t("Webhook أو بوت Telegram — الملخص اليومي والتنبيهات الفورية تصلك حيث تعمل.")}
            </span>
            {canManageChannels && (
              <button className="btn btn-sm btn-primary" style={{ marginInlineStart: "auto" }} onClick={openAdd}>
                ＋ {t("إضافة قناة")}
              </button>
            )}
          </div>
          {chMsg && <Alert kind={chMsg.kind === "info" ? "info" : "error"}>{chMsg.text}</Alert>}
          {chans.data && chans.data.items.some((ch) => ch.consecutive_failures >= 3) && (
            <div style={{ background: "#fef3c7", border: "1px solid #f59e0b", color: "#7c2d12", borderRadius: 8, padding: "8px 10px", fontSize: 12.5, marginBottom: 8 }}>
              ⚠️ {t("قنوات متعطلة:")}{" "}
              <b>{chans.data.items.filter((ch) => ch.consecutive_failures >= 3).map((ch) => ch.name).join(" · ")}</b>
              {" — "}{t("فشلت 3 محاولات متتالية على الأقل. جرّبها الآن أو عدّل إعدادها (المدير وصله إنذار داخلي).")}
            </div>
          )}

          {chans.loading ? <Loading /> : chans.data && chans.data.items.length ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>{t("القناة")}</th>
                    <th>{t("الهدف")}</th>
                    <th>{t("الأحداث")}</th>
                    <th>{t("آخر إرسال")}</th>
                    <th>{t("الحالة")}</th>
                    {canManageChannels && <th style={{ width: 210 }}>{t("إجراءات")}</th>}
                  </tr>
                </thead>
                <tbody>
                  {chans.data.items.map((ch) => (
                    <tr key={ch.id} style={{ opacity: ch.enabled ? 1 : 0.55 }}>
                      <td>
                        {ch.kind === "telegram" ? "✈️" : "🔗"} <b>{ch.name}</b>
                        <div className="muted" style={{ fontSize: 11 }}>{ch.kind === "telegram" ? "Telegram" : "Webhook"}</div>
                      </td>
                      <td style={{ fontSize: 12 }}>
                        <div dir="ltr" style={{ textAlign: "right" }}>{ch.url}</div>
                        {ch.chat_id && <div className="muted" dir="ltr" style={{ textAlign: "right" }}>chat: {ch.chat_id}</div>}
                        {ch.kind === "webhook" && ch.has_secret && <div className="muted" style={{ fontSize: 11 }}>🔏 {t("موقّع بـHMAC")}</div>}
                      </td>
                      <td style={{ fontSize: 12 }}>
                        {ch.on_digest ? `📋 ${t("ملخص")}` : ""}
                        {ch.on_digest && ch.on_alerts ? " · " : ""}
                        {ch.on_alerts ? `🔔 ${t("تنبيهات")}` : ""}
                        {!ch.on_digest && !ch.on_alerts ? "—" : ""}
                      </td>
                      <td className="muted" style={{ fontSize: 12 }}>{ch.last_sent_at ? dateTime(ch.last_sent_at) : "—"}</td>
                      <td style={{ fontSize: 12 }} title={ch.last_error ?? undefined}>
                        {ch.last_status === "ok" ? <span style={{ color: "var(--ok, #15803d)" }}>✅ {t("ناجح")}</span>
                          : ch.last_status === "fail" ? (
                            <span style={{ color: "var(--danger, #b91c1c)" }}>
                              ⛔ {t("فشل")}{ch.consecutive_failures > 1 ? ` ×${ch.consecutive_failures}` : ""}
                            </span>
                          ) : <span className="muted">{t("لم تُجرّب")}</span>}
                        {!ch.enabled && <div className="muted">{t("معطّلة")}</div>}
                      </td>
                      {canManageChannels && (
                        <td style={{ whiteSpace: "nowrap" }}>
                          <button className="btn btn-sm" onClick={() => void testChannel(ch)}>{t("تجربة")}</button>{" "}
                          <button className="linklike" style={{ fontSize: 12 }} onClick={() => openEdit(ch)}>{t("تعديل")}</button>{" "}
                          <button className="linklike" style={{ fontSize: 12 }} onClick={() => void toggleChannel(ch)}>
                            {ch.enabled ? t("تعطيل") : t("تفعيل")}
                          </button>{" "}
                          <button className="linklike" style={{ fontSize: 12 }} onClick={() => void removeChannel(ch)}>🗑</button>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Empty>{t("لا قنوات بعد — أضف ويبهوك أو بوت Telegram ليصلك الملخص والتنبيهات خارج النظام.")}</Empty>
          )}
        </div>
      )}

      {chOpen && (
        <Modal title={chEditId ? `✏️ ${t("تعديل قناة")}` : `＋ ${t("قناة تنبيهات جديدة")}`} onClose={() => setChOpen(false)}>
          <form onSubmit={(e) => { e.preventDefault(); void saveChannel(); }}>
            <Field label={t("النوع")}>
              <select value={chForm.kind} onChange={(e) => setChForm({ ...chForm, kind: e.target.value })}>
                <option value="webhook">Webhook — أي نظام (Slack / Teams / خادمك)</option>
                <option value="telegram">Telegram Bot</option>
              </select>
            </Field>
            <Field label={t("الاسم")}>
              <input value={chForm.name} onChange={(e) => setChForm({ ...chForm, name: e.target.value })} required maxLength={100} />
            </Field>
            {chForm.kind === "telegram" ? (
              <>
                <Field label={t("توكن البوت")} hint={t("من @BotFather — يُقنَّع بعد الحفظ ولا يُعرض مرة أخرى.")}>
                  <input dir="ltr" value={chForm.url} onChange={(e) => setChForm({ ...chForm, url: e.target.value })} required />
                </Field>
                <Field label={t("معرّف المحادثة chat_id")} hint={t("مثال: -1001234567890 للمجموعة، أو رقمك الشخصي.")}>
                  <input dir="ltr" value={chForm.chat_id} onChange={(e) => setChForm({ ...chForm, chat_id: e.target.value })} required />
                </Field>
              </>
            ) : (
              <>
                <Field label={t("عنوان الويبهوك")} hint={t("HTTPS يُفضَّل — يُرسل إليه POST بجسم JSON.")}>
                  <input dir="ltr" value={chForm.url} onChange={(e) => setChForm({ ...chForm, url: e.target.value })} required />
                </Field>
                <Field label={t("سر التوقيع (اختياري)")} hint={t("لتوقيع الحِمل في ترويسة X-ERP-Signature بـHMAC-SHA256.")}>
                  <input dir="ltr" value={chForm.secret} onChange={(e) => setChForm({ ...chForm, secret: e.target.value })} />
                </Field>
              </>
            )}
            <div style={{ display: "flex", gap: 16, flexWrap: "wrap", margin: "10px 0" }}>
              <label style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 13 }}>
                <input type="checkbox" checked={chForm.enabled} onChange={(e) => setChForm({ ...chForm, enabled: e.target.checked })} />
                {t("مفعّلة")}
              </label>
              <label style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 13 }}>
                <input type="checkbox" checked={chForm.on_digest} onChange={(e) => setChForm({ ...chForm, on_digest: e.target.checked })} />
                📋 {t("الملخص اليومي")}
              </label>
              <label style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 13 }}>
                <input type="checkbox" checked={chForm.on_alerts} onChange={(e) => setChForm({ ...chForm, on_alerts: e.target.checked })} />
                🔔 {t("التنبيهات الفورية")}
              </label>
            </div>
            <div className="form-actions">
              <button type="submit" className="btn btn-primary" disabled={chBusy}>{chBusy ? "..." : t("حفظ")}</button>
              <button type="button" className="btn" onClick={() => setChOpen(false)}>{t("إلغاء")}</button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
