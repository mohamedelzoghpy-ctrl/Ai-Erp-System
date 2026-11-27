/** مشتركات شاشة العملاء المحتملين — الأنواع ومراحل البيع وتسميات المصادر وشارة المرحلة (مقسّم من Crm.tsx). */

/** مراحل العميل المحتمل بألوانها. */
export const STAGES: { key: string; color: string; bg: string }[] = [
  { key: "new", color: "#57606a", bg: "#eaeef2" },
  { key: "contacted", color: "#0d47a1", bg: "#e3f2fd" },
  { key: "qualified", color: "#6b21a8", bg: "#f3e8ff" },
  { key: "won", color: "#15803d", bg: "#dcfce7" },
  { key: "lost", color: "#b42318", bg: "#fee4e2" },
];
export const SOURCES = ["walk_in", "phone", "social", "referral", "exhibition", "other"];

export type Lead = {
  id: number;
  code: string;
  name: string;
  company_name: string | null;
  phone: string | null;
  email: string | null;
  address: string | null;
  source: string;
  status: string;
  expected_value: string;
  assigned_rep_id: number | null;
  next_follow_up_at: string | null;
  lost_reason: string | null;
  notes: string | null;
  converted_customer_id: number | null;
  created_at: string;
};

export type CrmFunnelOut = {
  stages: { stage: string; count: number; expected_value: string }[];
  open_pipeline_value: string;
  won_count: number;
  won_value: string;
  lost_count: number;
  win_rate_pct?: number | null;
  avg_won_value?: string | null;
  avg_days_to_win?: number | null;
};
export type CrmSourceRow = { source: string; count: number; won_count: number; lost_count: number; open_count: number; won_value: string; win_rate_pct?: number | null };
export type CrmTaskOut = { id: number; lead_id: number; lead_name?: string | null; lead_code?: string | null; body: string; due_at?: string | null; done_at?: string | null; created_at: string };
export type CrmRepPerfRow = { rep_id?: number | null; rep_name?: string | null; open_leads: number; open_pipeline_value: string; won_count: number; won_value: string; lost_count: number; win_rate_pct?: number | null };
export type CrmStaleRow = { id: number; code: string; name: string; company_name?: string | null; phone?: string | null; status: string; expected_value: string; assigned_rep_id?: number | null; rep_name?: string | null; last_activity_at: string; stale_days: number };

/** تحويل ISO إلى صيغة datetime-local للإدخال. */
export const dtLocal = (iso?: string | null) => iso ? new Date(iso).toLocaleString("sv-SE").replace(" ", "T").slice(0, 16) : "";

export function StageBadge({ status }: { status: string }) {
  const s = STAGES.find((x) => x.key === status) ?? STAGES[0];
  const labels: Record<string, string> = {
    new: "جديد",
    contacted: "تم التواصل",
    qualified: "مؤهل",
    won: "تحوّل لعميل",
    lost: "مفقود",
  };
  return (
    <span className="badge" style={{ background: s.bg, color: s.color, borderRadius: 999, padding: "2px 10px", fontSize: 12, fontWeight: 700 }}>
      {labels[status] ?? status}
    </span>
  );
}

export const SOURCE_LABELS: Record<string, string> = {
  walk_in: "زائر / مباشر",
  phone: "اتصال هاتفي",
  social: "سوشيال ميديا",
  referral: "توصية عميل",
  exhibition: "معرض أو مؤتمر",
  other: "أخرى",
};

export const STAGE_LABELS: Record<string, string> = {
  new: "جديد",
  contacted: "تم التواصل",
  qualified: "مؤهل",
  won: "تحوّل لعميل",
  lost: "مفقود",
};

/** صف عرض السعر داخل نافذة التحويل. */
export type QuoteRow = { product_id: number | ""; quantity: string; unit_price: string };

/** حقول نموذج إضافة/تعديل العميل المحتمل. */
export type LeadForm = {
  name: string;
  company_name: string;
  phone: string;
  email: string;
  address: string;
  source: string;
  status: string;
  expected_value: string;
  assigned_rep_id: string;
  next_follow_up_at: string;
  lost_reason: string;
  notes: string;
};

/** معاينة استيراد Excel للعملاء المحتملين. */
export type ImportPreview = { planned: any[]; errors: any[]; duplicates: number };

/** نتيجة الاستيراد النهائية. */
export type ImportResult = { created: number; skipped: any[]; errors: any[] };
