/** نافذة معاينة المستند المفلتر قبل الطباعة (مقسّم من Accounts.tsx). */
import { Empty, Modal } from "../../ui";
import { printDoc, type FilterDoc } from "./shared";

export function DocPreviewModal({ doc, onClose }: { doc: FilterDoc; onClose: () => void }) {
  return (
    <Modal title={`👁️ معاينة — ${doc.title}`} onClose={onClose} wide>
      <h3 style={{ textAlign: "center", margin: "0 0 4px" }}>{doc.title}</h3>
      <p className="muted" style={{ textAlign: "center", marginTop: 0, fontSize: 13 }}>{doc.subtitle}</p>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>{doc.headers.map((h) => <th key={h}>{h}</th>)}</tr>
          </thead>
          <tbody>
            {doc.rows.length > 0 ? (
              doc.rows.map((r, i) => (
                <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>
              ))
            ) : (
              <tr><td colSpan={doc.headers.length}><Empty>لا توجد بيانات</Empty></td></tr>
            )}
          </tbody>
        </table>
      </div>
      <p style={{ textAlign: "center", fontWeight: 700 }}>{doc.totalLabel}: {doc.total}</p>
      <div className="form-actions">
        <button className="btn-print pill-lg" onClick={() => printDoc(doc)}>طباعة</button>
        <button className="btn btn-primary" onClick={onClose}>إغلاق</button>
      </div>
    </Modal>
  );
}

