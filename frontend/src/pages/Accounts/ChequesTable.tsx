/** جدول حافظة الشيكات — إجراءات التحصيل والإيداع والارتجاع والصرف البنكي (مقسّم من Accounts.tsx). */
import { useState } from "react";
import { api, qs } from "../../api";
import { useI18n } from "../../i18n";
import { chequeStatusLabel, dateOnly, money } from "../../format";
import { useAction, useFetch } from "../../hooks";
import type { Cheque, ChequeDirection, ChequeStatus } from "../../types";
import { Alert, Empty, Field, Loading, Modal } from "../../ui";

export function ChequeActionDialog({ cheque, action, onClose, onDone }: { cheque: Cheque; action: "collect" | "deposit"; onClose: () => void; onDone: () => void }) {
  const isCollect = action === "collect";
  const { t } = useI18n();
  const [targetId, setTargetId] = useState<number | "">("");
  const { busy, error, run } = useAction();
  const targets = useFetch(
    () => api.get<{ id: number; name: string; is_active: boolean }[]>(isCollect ? "/safes" : "/banks"),
    `chq-target-${action}`
  );

  return (
    <Modal title={isCollect ? `${t("تحصيل الشيك ")}${cheque.number}` : `${t("إيداع الشيك ")}${cheque.number}`} onClose={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void run(async () => {
            if (isCollect) await api.post(`/cheques/${cheque.id}/collect`, { safe_id: targetId });
            else await api.post(`/cheques/${cheque.id}/deposit`, { bank_id: targetId });
            onDone();
          });
        }}
      >
        <Alert>{error}</Alert>
        <p className="muted" style={{ marginTop: 0 }}>
          {t("مبلغ الشيك: ")}<b>{money(cheque.amount)}</b> — {isCollect ? t("يُضاف إلى الخزينة") : t("يُضاف إلى حساب البنك")}
        </p>
        <Field label={isCollect ? t("الخزينة") : t("البنك")}>
          <select value={String(targetId)} onChange={(e) => setTargetId(e.target.value === "" ? "" : Number(e.target.value))} required autoFocus>
            <option value="">{t("— اختر —")}</option>
            {(targets.data ?? []).filter((t) => t.is_active).map((t) => (
              <option key={t.id} value={t.id}>{t.name}</option>
            ))}
          </select>
        </Field>
        <div className="form-actions">
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? "…" : t("تأكيد")}
          </button>
          <button type="button" className="btn" onClick={onClose}>
            {t("إلغاء")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

export function ChequesTable({
  direction,
  status,
  bankId,
  branchId,
  dateFrom,
  dateTo,
  onChanged,
}: {
  direction?: ChequeDirection | "";
  status?: ChequeStatus | "";
  bankId?: number | "";
  branchId?: number | "";
  dateFrom?: string;
  dateTo?: string;
  onChanged: () => void;
}) {
  const { t } = useI18n();
  const list = useFetch(
    () => api.get<Cheque[]>(`/cheques?${qs({ direction: direction || undefined, status: status || undefined, bank_id: bankId || undefined, branch_id: branchId || undefined, date_from: dateFrom || undefined, date_to: dateTo || undefined })}`),
    `cheques-${direction}-${status}-${bankId}-${branchId}-${dateFrom}-${dateTo}`
  );
  const [actionState, setActionState] = useState<{ cheque: Cheque; action: "collect" | "deposit" } | null>(null);
  const act = useAction();

  const doReturn = (c: Cheque) => {
    if (!confirm(`${t("ارتجاع الشيك ")}${c.number}${t(" بمبلغ ")}${money(c.amount)}${t("؟ سيُلغى السند المرتبط ويرجع رصيد الطرف.")}`)) return;
    void act.run(async () => {
      await api.post(`/cheques/${c.id}/return`);
      list.reload();
      onChanged();
    });
  };
  const doCashOut = (c: Cheque) => {
    if (!confirm(`${t("تأكيد صرف الشيك ")}${c.number}${t(" من البنك بمبلغ ")}${money(c.amount)}${t("؟ سيُخصم من رصيد البنك.")}`)) return;
    void act.run(async () => {
      await api.post(`/cheques/${c.id}/cash-out`);
      list.reload();
      onChanged();
    });
  };

  return (
    <>
      <Alert>{list.error || act.error}</Alert>
        <div className="table-wrap">
          {list.loading && !list.data ? (
            <Loading />
          ) : list.data && list.data.length > 0 ? (
            <table>
              <thead>
                <tr>
                  <th>{t("الرقم")}</th>
                  <th>{t("الاتجاه")}</th>
                  <th>{t("اسم الفرع")}</th>
                  <th>{t("رقم الشيك")}</th>
                  <th>{t("البنك")}</th>
                  <th>{t("الطرف")}</th>
                  <th>{t("تاريخ الشيك")}</th>
                  <th>{t("الاستحقاق")}</th>
                  <th className="num">{t("المبلغ")}</th>
                  <th>{t("الحالة")}</th>
                  <th>{t("إجراءات")}</th>
                </tr>
              </thead>
              <tbody>
                {list.data.map((c) => (
                  <tr key={c.id}>
                    <td dir="ltr">{c.direction === "received" ? "IN" : "OUT"}-{c.id}</td>
                    <td>{c.direction === "received" ? t("مقبوض") : t("مصروف")}</td>
                    <td>{c.bank_branch_name ?? "—"}</td>
                    <td dir="ltr">{c.number}</td>
                    <td>{c.bank_name ?? "—"}</td>
                    <td>{c.party_name ?? "—"}</td>
                    <td>{dateOnly(c.cheque_date)}</td>
                    <td>{c.due_date ? dateOnly(c.due_date) : "—"}</td>
                    <td className="num">{money(c.amount)}</td>
                    <td>
                      <span className={`badge ${c.status === "collected" || c.status === "cashed" ? "badge-confirmed" : c.status === "returned" ? "badge-cancelled" : "badge-draft"}`}>
                        {chequeStatusLabel(c.status)}
                      </span>
                    </td>
                    <td className="actions">
                      {c.direction === "received" && c.status === "under_collection" && (
                        <>
                          <button className="btn btn-sm" onClick={() => setActionState({ cheque: c, action: "collect" })}>
                            {t("💵 تحصيل")}
                          </button>{" "}
                          <button className="btn btn-sm" onClick={() => setActionState({ cheque: c, action: "deposit" })}>
                            {t("🏦 إيداع")}
                          </button>{" "}
                        </>
                      )}
                      {c.direction === "issued" && c.status === "issued" && (
                        <button className="btn btn-sm" onClick={() => doCashOut(c)}>
                          {t("🏦 تم الصرف")}
                        </button>
                      )}
                      {(c.status === "under_collection" || c.status === "issued") && (
                        <button
                          className="btn btn-sm"
                          style={{ color: "var(--danger)", borderColor: "var(--danger)" }}
                          onClick={() => doReturn(c)}
                        >
                          {t("↩️ ارتجاع")}
                        </button>
                      )}
                      {(c.status === "collected" || c.status === "cashed" || c.status === "returned") && <span className="muted">—</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty>{t("لا توجد شيكات.")}</Empty>
          )}
        </div>
      {actionState && (
        <ChequeActionDialog
          cheque={actionState.cheque}
          action={actionState.action}
          onClose={() => setActionState(null)}
          onDone={() => {
            setActionState(null);
            list.reload();
            onChanged();
          }}
        />
      )}
    </>
  );
}

