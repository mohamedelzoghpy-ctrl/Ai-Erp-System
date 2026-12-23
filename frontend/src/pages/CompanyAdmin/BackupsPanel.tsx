/** لوحة النسخ الاحتياطي — إنشاء نسخة وجدول النسخ مع نوافذ الحذف والاستعادة (مقسّم من CompanyAdmin.tsx). */
import { useState } from "react";
import { api } from "../../api";
import { useAction, useFetch, useNow } from "../../hooks";
import { Alert, Empty, Field, Modal } from "../../ui";

/** تنسيق تاريخ+وقت عربي مقروء: «١٣ نوفمبر ٢٠٢٦، ١٢:٠٠:٤٦ ص». */
function fmtDateTimeAr(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("ar-EG", { year: "numeric", month: "long", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

/** صف نسخة احتياطية كما يعيده الخادم. */
interface BackupRow {
  name: string;
  type?: string | null;
  generated_at?: string | null;
  size?: number | null;
  valid?: { ok: boolean; detail?: string } | null;
}

/** نتيجة الاستعادة: عدد الصفوف والجداول. */
interface RestoreResult {
  rows?: number;
  tables?: number;
}

/** تنسيق حجم ملف: KB أو MB بأقرب خانة. */
function fmtSize(bytes?: number | null): string {
  if (!bytes || bytes <= 0) return "0 ك.ب";
  const kb = bytes / 1024;
  if (kb < 1024) return `${Math.round(kb)} ك.ب`;
  return `${(kb / 1024).toFixed(1)} م.ب`;
}

/** النسخ الاحتياطي: إنشاء نسخة يدوية، مؤشر صحة النسخ التلقائية، وتنزيل/حذف/استعادة النسخ. */
export function BackupsPanel({ platform }: { platform: boolean }) {
  const [bkTick, setBkTick] = useState(0);
  const [bkCreating, setBkCreating] = useState(false);
  const [bkNote, setBkNote] = useState<string | null>(null);
  const [bkError, setBkError] = useState<string | null>(null);
  const [delBk, setDelBk] = useState<BackupRow | null>(null);
  const [restoreBk, setRestoreBk] = useState<BackupRow | null>(null);
  const [restoreConfirmText, setRestoreConfirmText] = useState("");
  const [restoreBusy, setRestoreBusy] = useState(false);
  const backups = useFetch(
    () => (platform ? api.get<BackupRow[]>("/admin/backups") : Promise.resolve([])),
    `admin-backups-${bkTick}`,
  );
  const dl = useAction();
  const now = useNow();
  return (
    <>
      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 4 }}>
          <h2 style={{ margin: 0 }}>💾 النسخ الاحتياطي</h2>
          <button
            className="btn btn-primary"
            disabled={bkCreating}
            onClick={async () => {
              setBkCreating(true);
              setBkError(null);
              setBkNote(null);
              try {
                const r: BackupRow = await api.post("/admin/backups", {});
                setBkNote(`أُنشئت نسخة ${r?.name} (${fmtSize(r?.size ?? 0)})`);
                setBkTick((tick) => tick + 1);
              } catch (err) {
                setBkError((err as Error).message);
              } finally {
                setBkCreating(false);
              }
            }}
          >
            {bkCreating ? "جارٍ إنشاء النسخة…" : "+ إنشاء نسخة الآن"}
          </button>
        </div>
        <p className="muted" style={{ fontSize: 13, margin: "0 0 12px" }}>
          نسخة كاملة لقاعدة البيانات: كل الجداول مع صور المنتجات وسجل التدقيق — بصيغة JSON مضغوطة. تعمل النسخ التلقائية كل ساعتين ويُحتفظ بأحدث 10 نسخ منها إجمالًا؛ ويمكنك إنشاء نسخة يدوية متى شئت دون حذفها آليًا. الاستعادة تستبدل البيانات الحالية بالكامل، فاحتفظ بنسخة خارج الجهاز قبل أي عملية خطرة.
        </p>

        {(() => {
          const autoRows = (backups.data ?? []).filter((b: BackupRow) => b.type === "json_auto" || b.type === "sql_auto");
          if (autoRows.length === 0) {
            return (
              <div dir="rtl" style={{ marginBottom: 10, padding: "8px 12px", borderRadius: 8, fontSize: 13, background: "#fff4d6", color: "#9a6700" }}>
                🟠 لا نسخ تلقائية بعد — أول نسخة تُنشأ تلقائيًا بعد دقيقة من إقلاع النظام
              </div>
            );
          }
          // S6959: قيمة ابتدائية صريحة — التاريخ الفارغ يُخسَّر المقارنة فالأحدث يفوز دائمًا
          const newestAuto = autoRows.reduce((acc: BackupRow, b: BackupRow) => ((b.generated_at || "") > (acc.generated_at || "") ? b : acc), { name: "", generated_at: "" });
          const minutes = Math.max(0, Math.floor((now - new Date(newestAuto.generated_at ?? "").getTime()) / 60000));
          const healthy = minutes <= 150;
          const downtimeSuspect = minutes <= 210; // نوم/إغلاق الجهاز — النسخ تُستأنف تلقائيًا عند الفتح
          const when = minutes < 1 ? "أقل من دقيقة" : minutes < 60 ? `${minutes} دقيقة` : `${Math.floor(minutes / 60)} ساعة و${minutes % 60} دقيقة`;
          if (healthy) {
            return (
              <div dir="rtl" style={{ marginBottom: 10, padding: "8px 12px", borderRadius: 8, fontSize: 13, background: "var(--ok-bg)", color: "var(--ok)" }}>
                🟢 النسخ التلقائية تعمل بانتظام — آخر نسخة قبل {when} ({newestAuto.type === "sql_auto" ? "SQL" : "JSON"})
              </div>
            );
          }
          if (downtimeSuspect) {
            return (
              <div dir="rtl" style={{ marginBottom: 10, padding: "8px 12px", borderRadius: 8, fontSize: 13, background: "#fff4d6", color: "#9a6700" }}>
                🟠 الجهاز كان متوقفًا أو نائمًا — النسخ التلقائية تُستأنف تلقائيًا خلال دقائق من فتح الجهاز (آخر نسخة قبل {when}).
              </div>
            );
          }
          return (
            <div dir="rtl" style={{ marginBottom: 10, padding: "8px 12px", borderRadius: 8, fontSize: 13, background: "#fee4e2", color: "#b42318" }}>
              🔴 آخر نسخة تلقائية قبل {when} — المتوقع كل ساعتين! تحقق من حاوية النسخ (<code>docker logs ai-erp-system-1-db-backup-1</code>).
            </div>
          );
        })()}

        <Alert>{bkError}</Alert>
        {bkNote && (
          <div dir="rtl" style={{ marginBottom: 10, padding: "8px 12px", borderRadius: 8, fontSize: 13, background: "var(--ok-bg)", color: "var(--ok)" }}>
            ✅ {bkNote}
          </div>
        )}

        {(() => {
          const rows = [...(backups.data ?? [])].sort((a: BackupRow, b: BackupRow) => (b.generated_at || "").localeCompare(a.generated_at || ""));
          const newest = rows[0]?.name;
          const totalSize = rows.reduce((s: number, b: BackupRow) => s + (b.size ?? 0), 0);
          if (rows.length === 0) {
            return <Empty>لا نسخ احتياطية بعد — اضغط «إنشاء نسخة الآن» للبدء.</Empty>;
          }
          return (
            <>
              <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginBottom: 12 }}>
                <div className="card card-pad" style={{ flex: 1, minWidth: 130 }}>
                  <div className="muted" style={{ fontSize: 12 }}>عدد النسخ</div>
                  <div style={{ fontWeight: 800, fontSize: 18 }}>{rows.length}</div>
                </div>
                <div className="card card-pad" style={{ flex: 1, minWidth: 130 }}>
                  <div className="muted" style={{ fontSize: 12 }}>إجمالي الحجم</div>
                  <div style={{ fontWeight: 800, fontSize: 18 }}>{fmtSize(totalSize)}</div>
                </div>
                <div className="card card-pad" style={{ flex: 2, minWidth: 220 }}>
                  <div className="muted" style={{ fontSize: 12 }}>أحدث نسخة</div>
                  <div style={{ fontWeight: 800, fontSize: 14 }} dir="ltr">{newest}</div>
                </div>
              </div>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>الملف</th>
                      <th>النوع</th>
                      <th>السلامة</th>
                      <th>تاريخ الإنشاء</th>
                      <th className="num">الحجم</th>
                      <th className="actions">إجراءات</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((b: BackupRow) => {
                      const kind = b.type ?? "json_manual";
                      const kindLabel = kind === "sql_auto" ? "SQL تلقائية" : kind === "json_auto" ? "JSON كل ساعتين" : "JSON يدوية";
                      const kindStyle = kind === "sql_auto"
                        ? { background: "#e3f2fd", color: "#0d47a1" }
                        : kind === "json_auto"
                          ? { background: "#dcfce7", color: "#15803d" }
                          : { background: "#f6f8fa", color: "#57606a" };
                      return (
                      <tr key={b.name}>
                        <td dir="ltr">
                          <b>{b.name}</b>
                          {b.name === newest && (
                            <span className="badge badge-confirmed" style={{ marginInlineStart: 8, fontSize: 11 }}>الأحدث</span>
                          )}
                        </td>
                        <td>
                          <span className="badge" style={{ ...kindStyle, borderRadius: 999, padding: "2px 10px", fontSize: 12, fontWeight: 700 }}>
                            {kindLabel}
                          </span>
                        </td>
                        <td>
                          {b.valid?.ok
                            ? <span style={{ color: "#15803d", fontSize: 12 }} title={b.valid.detail}>✅ سليمة</span>
                            : <span style={{ color: "#b42318", fontSize: 12, fontWeight: 700 }} title={b.valid?.detail}>⚠️ تالفة</span>}
                        </td>
                        <td>{fmtDateTimeAr(b.generated_at)}</td>
                        <td className="num">{fmtSize(b.size)}</td>
                        <td className="actions">
                          <button className="btn btn-sm" disabled={dl.busy} onClick={() => void dl.run(() => api.download(`/admin/backups/${b.name}/download`, b.name))}>
                            ⬇️ تنزيل
                          </button>{" "}
                          {b.valid?.ok && b.name.endsWith(".json.gz") &&
                            <button className="btn btn-sm" disabled={dl.busy}
                              title="مطابقة مخزون الشركة الحالية وقت حفظ النسخة دون استعادة"
                              onClick={() => void dl.run(() => api.download(
                                `/admin/backups/${b.name}/inventory.xlsx`, `inventory-${b.name.slice(0, -8)}.xlsx`
                              ))}>مخزون اللقطة Excel</button>}
                          {kind !== "sql_auto" && (
                            <>
                              <button className="btn btn-sm" style={{ color: "#b42318", borderColor: "#b42318" }} onClick={() => setDelBk(b)}>
                                حذف
                              </button>{" "}
                              <button
                                className="btn-delete"
                                disabled={Boolean(b.valid && !b.valid.ok)}
                                title={b.valid && !b.valid.ok ? "نسخة تالفة — لا يمكن الاستعادة منها" : undefined}
                                onClick={() => { setRestoreBk(b); setRestoreConfirmText(""); }}
                              >
                                ♻️ استعادة
                              </button>
                            </>
                          )}
                          {kind === "sql_auto" && (
                            <small className="muted" style={{ fontSize: 11 }}>تُدار تلقائيًا — تُستعاد عبر psql</small>
                          )}
                        </td>
                      </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          );
        })()}
      </div>

      {delBk && (
        <Modal title={`حذف نسخة احتياطية — ${delBk.name}`} onClose={() => setDelBk(null)}>
          <p style={{ margin: "0 0 6px" }}>
            سيُحذف ملف النسخة <b dir="ltr">{delBk.name}</b> ({fmtSize(delBk.size)}) نهائيًا.
            البيانات الحالية لا تتأثر — لكنك ستفقد هذه النسخة إلى الأبد.
          </p>
          <div className="form-actions" style={{ marginTop: 14 }}>
            <button
              className="btn-delete"
              onClick={async () => {
                try {
                  await api.del(`/admin/backups/${delBk.name}`);
                  setDelBk(null);
                  setBkError(null);
                  setBkNote(null);
                  setBkTick((tick) => tick + 1);
                } catch (err) {
                  setDelBk(null);
                  setBkError((err as Error).message);
                }
              }}
            >
              نعم، حذف النسخة
            </button>
            <button type="button" className="btn" onClick={() => setDelBk(null)}>إلغاء</button>
          </div>
        </Modal>
      )}

      {restoreBk && (
        <Modal title={`♻️ استعادة من ${restoreBk.name}`} onClose={() => { setRestoreBk(null); setRestoreConfirmText(""); }}>
          <div dir="rtl" style={{ marginBottom: 12, padding: "10px 12px", borderRadius: 8, fontSize: 13, background: "#fee4e2", color: "#b42318" }}>
            ⚠️ <b>عملية خطيرة ولا يمكن التراجع عنها:</b> ستُمسح كل البيانات الحالية في كل الشركات
            (أوامر، قيود، عملاء، مستخدمون…) وتُستبدل بمحتوى النسخة
            "<b dir="ltr">{restoreBk.name}</b>" من <b>{fmtDateTimeAr(restoreBk.generated_at)}</b>.
            ستحتاج إلى تسجيل دخول من جديد بعد اكتمالها.
          </div>
          <Field label="اكتب «استعادة» بالضبط للتأكيد">
            <input
              value={restoreConfirmText}
              onChange={(e) => setRestoreConfirmText(e.target.value)}
              placeholder="استعادة"
              dir="ltr"
            />
          </Field>
          <div className="form-actions" style={{ marginTop: 14 }}>
            <button
              className="btn-delete"
              disabled={restoreBusy || restoreConfirmText.trim() !== "استعادة"}
              onClick={async () => {
                setRestoreBusy(true);
                try {
                  const r: RestoreResult = await api.post(`/admin/backups/${restoreBk.name}/restore`, { confirm: restoreConfirmText.trim() });
                  setRestoreBk(null);
                  setRestoreConfirmText("");
                  setBkNote(`تمت الاستعادة — ${r?.rows} صف في ${r?.tables} جدول. سجّل الدخول من جديد.`);
                } catch (err) {
                  setRestoreBk(null);
                  setRestoreConfirmText("");
                  setBkError((err as Error).message);
                } finally {
                  setRestoreBusy(false);
                }
              }}
            >
              {restoreBusy ? "جارٍ الاستعادة…" : "استعادة البيانات"}
            </button>
            <button type="button" className="btn" onClick={() => { setRestoreBk(null); setRestoreConfirmText(""); }}>إلغاء</button>
          </div>
        </Modal>
      )}
    </>
  );
}
