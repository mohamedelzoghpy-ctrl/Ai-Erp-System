/** سند قبض/صرف — تسجيل المدفوعات مع بنود السند والعملة ومكان المبلغ (مقسّم من Accounts.tsx). */
import { useState } from "react";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { balanceNote, METHOD_LABEL, methodLabel, money } from "../../format";
import { useAction, useFetch } from "../../hooks";
import type { PaymentCategory, PaymentMethod } from "../../types";
import { Alert, Field, Modal } from "../../ui";
import type { FormEvent } from "react";
import { pathOf, today, type PartyKind } from "./shared";

// ------------------------------------------------------------ record a receipt / payment
export function PaymentDialog({
  kind,
  partyId,
  partyName,
  balance,
  onClose,
  onSaved,
}: {
  kind: PartyKind;
  partyId?: number; // fixed party (customers/suppliers pages) — omitted on the payments page flow
  partyName?: string;
  balance?: string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const isReceipt = kind === "customer";
  const fixedParty = partyId != null;
  const { t } = useI18n();
  const [amount, setAmount] = useState("");
  const [method, setMethod] = useState<PaymentMethod>("cash");
  const [paidOn, setPaidOn] = useState(today());
  const [reference, setReference] = useState("");
  const [notes, setNotes] = useState("");
  // بند السند = نوعه: أول حقل، ويحدد هل يلزم عميل/مورد أم لا
  const catKind = isReceipt ? "receipt" : "payment";
  const categories = useFetch(() => api.get<PaymentCategory[]>(`/payment-categories?kind=${catKind}`), `pay-categories-${catKind}`);
  const [categoryId, setCategoryId] = useState<number | "">("");
  const [addingCategory, setAddingCategory] = useState(false);
  const [newCategory, setNewCategory] = useState("");
  const [newCategoryNoParty, setNewCategoryNoParty] = useState(false);
  const [partyChoice, setPartyChoice] = useState<number | "">("");
  const [place, setPlace] = useState(""); // "safe:<id>" | "bank:<id>" — where the money lands for party-less vouchers
  const catAction = useAction();
  const { busy, error, run } = useAction();

  // Lists for the free (payments-page) flow; unused when the party is fixed.
  const parties = useFetch(
    () => (fixedParty ? Promise.resolve([]) : api.get<{ id: number; name: string; balance?: string }[]>(`/${pathOf(kind)}?limit=500`)),
    `paydlg-parties-${kind}`
  );
  const safes = useFetch(() => api.get<{ id: number; name: string; is_active: boolean }[]>("/safes"), "paydlg-safes");
  const banks = useFetch(() => api.get<{ id: number; name: string; is_active: boolean }[]>("/banks"), "paydlg-banks");

  const selCat = (categories.data ?? []).find((c) => c.id === categoryId) ?? null;
  const partyNeeded = fixedParty || selCat?.requires_party !== false;
  const chosenParty = fixedParty
    ? { id: partyId!, name: partyName ?? "", balance: balance ?? "0" }
    : (parties.data ?? []).find((p) => p.id === partyChoice) ?? null;

  const addCategory = () => {
    const name = newCategory.trim();
    if (!name) return;
    void catAction.run(async () => {
      const created = await api.post<PaymentCategory>("/payment-categories", { name, kind: catKind, requires_party: !newCategoryNoParty });
      setNewCategory("");
      setNewCategoryNoParty(false);
      setAddingCategory(false);
      categories.reload();
      setCategoryId(created.id);
    });
  };

  const currencies = useFetch(() => api.get<{ id: number; code: string; name: string; rate: string; is_active: boolean }[]>("/currencies"), "vouchers-currencies");
  const [currencyId, setCurrencyId] = useState("");
  const [foreignAmount, setForeignAmount] = useState("");
  const selCurrency = (currencies.data ?? []).find((x) => String(x.id) === currencyId);
  const fxBase = selCurrency && foreignAmount !== "" ? Number(foreignAmount) * Number(selCurrency.rate) : null;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      const body: Record<string, unknown> = {
        amount: currencyId !== "" && fxBase != null ? fxBase.toFixed(2) : amount,
        method,
        paid_on: paidOn,
        reference: reference.trim() || null,
        notes: notes.trim() || null,
        category_id: categoryId === "" ? null : categoryId,
      };
      if (partyNeeded) {
        body[isReceipt ? "customer_id" : "supplier_id"] = fixedParty ? partyId : partyChoice;
      }
      if (place !== "") {
        // تحديد مكان المبلغ (خزينة/بنك) متاح لكل السندات — وإجباري للسند بدون طرف
        const [placeKind, placeId] = place.split(":");
        body[placeKind === "safe" ? "safe_id" : "bank_id"] = Number(placeId);
      }
      if (currencyId !== "" && foreignAmount !== "") {
        body.currency_id = Number(currencyId);
        body.foreign_amount = foreignAmount;
      }
      await api.post("/payments", body);
      onSaved();
    });
  };

  return (
    <Modal title={fixedParty ? `${isReceipt ? t("تسجيل قبض من") : t("تسجيل دفعة إلى")} ${partyName}` : isReceipt ? t("سند قبض جديد") : t("سند صرف جديد")} onClose={onClose}>
      <form onSubmit={submit}>
        <Alert>{error}</Alert>
        {chosenParty && (
          <p className="muted" style={{ marginTop: 0 }}>
            {t("الرصيد الحالي: ")}<b>{money(chosenParty.balance)}</b> ({balanceNote(kind, chosenParty.balance ?? "0")})
          </p>
        )}
        <Field label={isReceipt ? t("بند القبض") : t("بند الصرف")} hint={fixedParty ? t("اختياري — اختر من القائمة أو أضف بندًا جديدًا") : t("نوع السند — اختر من القائمة أو أضف بندًا جديدًا")}>
          <div style={{ display: "flex", gap: 6 }}>
            <select
              value={String(categoryId)}
              onChange={(e) => setCategoryId(e.target.value === "" ? "" : Number(e.target.value))}
              style={{ flex: 1 }}
              autoFocus={!fixedParty}
            >
              <option value="">{fixedParty ? t("— بدون بند —") : t("— اختر البند —")}</option>
              {(categories.data ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}{c.requires_party ? "" : t(" (بدون ") + (isReceipt ? t("عميل") : t("مورد")) + ")"}
                </option>
              ))}
            </select>
            <button type="button" className="btn" onClick={() => setAddingCategory((v) => !v)}>
              {addingCategory ? t("إلغاء") : t("+ بند جديد")}
            </button>
          </div>
        </Field>
        {addingCategory && (
          <div style={{ display: "flex", gap: 6, alignItems: "center", marginBottom: 10, flexWrap: "wrap" }}>
            <input
              placeholder={`${t("اسم ")}${isReceipt ? t("بند القبض") : t("بند الصرف")}${t(" الجديد")}`}
              value={newCategory}
              onChange={(e) => setNewCategory(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  addCategory();
                }
              }}
              maxLength={150}
              style={{ flex: 1, minWidth: 160 }}
            />
            <label className="check" style={{ fontSize: 13, whiteSpace: "nowrap" }}>
              <input type="checkbox" checked={newCategoryNoParty} onChange={(e) => setNewCategoryNoParty(e.target.checked)} /> {t("بدون ")}{isReceipt ? t("عميل") : t("مورد")}
            </label>
            <button type="button" className="btn btn-primary" disabled={catAction.busy || !newCategory.trim()} onClick={addCategory}>
              {catAction.busy ? "…" : t("إضافة")}
            </button>
          </div>
        )}
        {catAction.error && <Alert>{catAction.error}</Alert>}
        {partyNeeded && !fixedParty && (
          <Field label={isReceipt ? t("العميل") : t("المورد")}>
            <select value={String(partyChoice)} onChange={(e) => setPartyChoice(e.target.value === "" ? "" : Number(e.target.value))} required>
              <option value="">{t("— اختر —")}</option>
              {(parties.data ?? []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}{p.balance != null ? ` — ${money(p.balance)}` : ""}
                </option>
              ))}
            </select>
          </Field>
        )}
        <Field
          label={t("الخزينة / البنك")}
          hint={partyNeeded ? t("اختياري — حدد اسم الخزينة أو البنك الذي سيوضع فيه المبلغ") : t("مكان حفظ المبلغ — إجباري للسند بدون طرف")}
        >
          <select value={place} onChange={(e) => setPlace(e.target.value)} required={!partyNeeded}>
            <option value="">{t("— اختر —")}</option>
            {(safes.data ?? []).filter((s) => s.is_active).map((s) => (
              <option key={`safe-${s.id}`} value={`safe:${s.id}`}>{t("خزينة: ")}{s.name}</option>
            ))}
            {(banks.data ?? []).filter((b) => b.is_active).map((b) => (
              <option key={`bank-${b.id}`} value={`bank:${b.id}`}>{t("بنك: ")}{b.name}</option>
            ))}
          </select>
        </Field>
        <div className="form-grid">
<Field label={t("العملة")} hint={t("اختياري — الافتراضي جنيه. فرق الصرف يُرحَّل آليًا عند السداد")}>
          <select value={currencyId} onChange={(e) => { setCurrencyId(e.target.value); setForeignAmount(""); }}>
            <option value="">{t("جنيه مصري (EGP)")}</option>
            {(currencies.data ?? []).filter((x) => x.is_active).map((x) => (
              <option key={x.id} value={x.id}>{x.code} — {x.name} @{money(x.rate)}</option>
            ))}
          </select>
        </Field>
        {selCurrency && (
          <Field label={t(`المبلغ (${selCurrency.code})`)} hint={t("المقابل بالجنيه يُحسب تلقائيًا")}>
            <input dir="ltr" type="number" step="0.01" min={0.01} value={foreignAmount} onChange={(e) => setForeignAmount(e.target.value)} required={currencyId !== ""} />
          </Field>
        )}
        {fxBase != null && <span className="field-hint">= {money(fxBase)} جنيه @ {money(selCurrency?.rate ?? "1")}</span>}
          <Field label={t("المبلغ")}>
            <input dir="ltr" type="number" inputMode="decimal" min="0.01" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} required autoFocus={fixedParty} />
          </Field>
          <Field label={t("التاريخ")}>
            <input type="date" value={paidOn} max={today()} onChange={(e) => setPaidOn(e.target.value)} required />
          </Field>
        </div>
        <div className="form-grid">
          <Field label={t("طريقة الدفع")}>
            <select value={method} onChange={(e) => setMethod(e.target.value as PaymentMethod)}>
              {(Object.keys(METHOD_LABEL) as PaymentMethod[]).map((m: PaymentMethod) => (
                <option key={m} value={m}>
                  {methodLabel(m)}
                </option>
              ))}
            </select>
          </Field>
          <Field label={t("المرجع")} hint={t("رقم الشيك أو التحويل (اختياري)")}>
            <input dir="ltr" value={reference} onChange={(e) => setReference(e.target.value)} maxLength={100} />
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

