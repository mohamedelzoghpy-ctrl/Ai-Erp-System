/** HR — الثوابت والملصقات المشتركة بين وحدات الصفحات (مقسّم من HR.tsx الأحادي — تدقيق 2026-11-18). */
import type { EmployeeStatus, HrContract, HrDocument, HrEmployeeMove, HrAttendance } from "../../types";

export const STATUS: Record<EmployeeStatus, string> = {
  active: "على رأس العمل",
  probation: "تحت التجربة",
  suspended: "موقوف",
  terminated: "منتهي الخدمة",
};

export const STATUS_BADGE: Record<EmployeeStatus, string> = {
  active: "badge badge-confirmed",
  probation: "badge badge-draft",
  suspended: "badge badge-off",
  terminated: "badge badge-off",
};

export const MOVE_TYPE: Record<HrEmployeeMove["move_type"], string> = {
  hire: "تعيين",
  promotion: "ترقية",
  transfer: "نقل/ثوابت",
  salary_change: "تغيير راتب",
  status_change: "تغيير حالة",
  termination: "إنهاء خدمة",
};

export const CONTRACT_KIND: Record<HrContract["kind"], string> = {
  unlimited: "غير محدد المدة",
  fixed: "محدد المدة",
  temp: "مؤقت",
  part_time: "عمل جزئي",
};

export const DOC_TYPE: Record<HrDocument["doc_type"], string> = {
  contract: "عقد",
  certificate: "شهادة",
  id: "هوية/رقم قومي",
  visa: "تأشيرة/إقامة",
  other: "أخرى",
};

export const ATT_STATUS: Record<HrAttendance["status"], string> = {
  present: "حاضر",
  late: "متأخر",
  absent: "غياب",
  excused: "غياب بعذر",
};

export const MONTH_NAMES = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"];

export function StatusBadgeHr({ status }: { status: EmployeeStatus }) {
  return <span className={STATUS_BADGE[status]}>{STATUS[status]}</span>;
}
