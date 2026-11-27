/** نافذة تسجيل شيك — استلام أو صرف شيك جديد بأرقام وتواريخ (مقسّم من Accounts.tsx). */
import { useState } from "react";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { money } from "../../format";
import { useAction, useFetch } from "../../hooks";
import type { ChequeDirection } from "../../types";
import { Alert, Field, Modal } from "../../ui";
import type { FormEvent } from "react";
import { today } from "./shared";

// ------------------------------------------------------------ cheques (حافظة الشيكات)
export function ChequeDialog({ direction, onClose, onSaved }: { direction: ChequeDirection; onClose: () => void; onSaved: () => void }) {
  const isReceive = direction === "received";
  const { t } = useI18n();
  const [number, setNumber] = useState("");
  const [bankId, setBankId] = useState<number | "">("");
  const [partyId, setPartyId] = useState<number | "">("");
  const [amount, setAmount] = useState("");
  const [chequeDate, setChequeDate] = useState(today());
  const [dueDate, setDueDate] = useState("");
  const [notes, setNotes] = useState("");
  const { busy, error, run } = useAction();

  const banks = useFetch(() => api.get<{ id: number; name: string; is_active: boolean }[]>("/banks"), "chq-banks");
  const parties = useFetch(
    () => api.get<{ id: number; name: string; balance?: string }[]>(`/${isReceive ? "customers" : "suppliers"}?limit=500`),
    `chq-parties-${direction}`
  );

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      await api.post("/cheques", {
        direction,
        number: number.trim(),
        bank_id: bankId,
        amount,
        ...(isReceive ? { customer_id: partyId } : { supplier_id: partyId }),
        cheque_date: chequeDate,
        due_date: dueDate || null,
        notes: notes.trim() || null,
      });
      onSaved();
    });
  };

  return (
    <Modal title={isReceive ? t("استلام شيك") : t("صرف شيك")} onClose={onClose}>
      <form onSubmit={submit}>
        <Alert>{error}</Alert>
        <div className="form-grid">
          <Field label={isReceive ? t("العميل") : t("المورد")}>
            <select value={String(partyId)} onChange={(e) => setPartyId(e.target.value === "" ? "" : Number(e.target.value))} required>
              <option value="">{t("— اختر —")}</option>
              {(parties.data ?? []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                  {p.balance != null ? ` — ${money(p.balance)}` : ""}
                </option>
              ))}
            </select>
          </Field>
          <Field label={t("رقم الشيك")}>
            <input dir="ltr" value={number} onChange={(e) => setNumber(e.target.value)} required maxLength={60} autoFocus />
          </Field>
        </div>
        <div className="form-grid">
          <Field label={t("البنك المسحوب عليه")}>
            <select value={String(bankId)} onChange={(e) => setBankId(e.target.value === "" ? "" : Number(e.target.value))} required>
              <option value="">{t("— اختر —")}</option>
              {(banks.data ?? []).filter((b) => b.is_active).map((b) => (
                <option key={b.id} value={b.id}>{b.name}</option>
              ))}
            </select>
          </Field>
          <Field label={t("المبلغ")}>
            <input dir="ltr" type="number" inputMode="decimal" min="0.01" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} required />
          </Field>
        </div>
        <div className="form-grid">
          <Field label={t("تاريخ الشيك")}>
            <input type="date" value={chequeDate} max={today()} onChange={(e) => setChequeDate(e.target.value)} required />
          </Field>
          <Field label={t("تاريخ الاستحقاق")} hint={t("اختياري")}>
            <input type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} />
          </Field>
        </div>
        <Field label={t("ملاحظات")}>
          <textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        <div className="form-actions">
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? t("جارٍ الحفظ…") : t("حفظ")}
          </button>
          <button type="button" className="btn" onClick={onClose}>
            {t("إلغاء")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

