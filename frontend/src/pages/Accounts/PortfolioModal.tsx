/** نافذة حافظة الشيكات — استعراض كل الشيكات مع فلتر الحالة (مقسّم من Accounts.tsx). */
import { useState } from "react";
import { useI18n } from "../../i18n";
import { CHEQUE_STATUS_LABEL, chequeStatusLabel } from "../../format";
import type { ChequeStatus } from "../../types";
import { Modal } from "../../ui";
import { ChequesTable } from "./ChequesTable";

export function PortfolioModal({ onClose, onChanged }: { onClose: () => void; onChanged: () => void }) {
  const { t } = useI18n();
  const [statusFilter, setStatusFilter] = useState<"" | ChequeStatus>("");
  return (
    <Modal title={t("📁 حافظة الشيكات")} onClose={onClose} wide>
      <div style={{ marginBottom: 10, display: "flex", gap: 8 }}>
        <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value as "" | ChequeStatus)}>
          <option value="">{t("كل الحالات")}</option>
          {(Object.keys(CHEQUE_STATUS_LABEL) as ChequeStatus[]).map((s: ChequeStatus) => (
            <option key={s} value={s}>
              {chequeStatusLabel(s)}
            </option>
          ))}
        </select>
      </div>
      <ChequesTable status={statusFilter} onChanged={onChanged} />
    </Modal>
  );
}

