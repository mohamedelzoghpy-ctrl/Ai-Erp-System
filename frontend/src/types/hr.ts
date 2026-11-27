import type { ORMModel } from "./platform";

// ===== مولّد آليًا من schemas.py + qc.py (v4: Decimal=string) =====
export interface HrJobTitle extends ORMModel {
  company_id: number;
  name: string;
  description?: string | null;
  min_salary?: string | null;
  max_salary?: string | null;
  is_active: boolean;
  created_at: string;
}
export interface HrGrade extends ORMModel {
  company_id: number;
  name: string;
  min_salary?: string | null;
  max_salary?: string | null;
  is_active: boolean;
  created_at: string;
}
export interface HrEmployee extends ORMModel {
  company_id: number;
  code: string;
  full_name: string;
  national_id?: string | null;
  insurance_number?: string | null;
  gender?: string | null;
  birth_date?: string | null;
  nationality?: string | null;
  phone?: string | null;
  email?: string | null;
  address?: string | null;
  department_id?: number | null;
  department_name?: string | null;
  job_title_id?: number | null;
  job_title_name?: string | null;
  grade_id?: number | null;
  branch_id?: number | null;
  branch_name?: string | null;
  manager_id?: number | null;
  manager_name?: string | null;
  user_id?: number | null;
  hire_date: string;
  basic_salary?: string | null;
  bank_account?: string | null;
  status: string;
  terminated_at?: string | null;
  termination_reason?: string | null;
  notes?: string | null;
  is_active: boolean;
  contracts_count: number;
  created_at: string;
}
export interface HrEmployeeDetail extends HrEmployee {
  contracts: HrContract[];
  documents: HrDocument[];
  moves: HrEmployeeMove[];
}
export interface HrContract extends ORMModel {
  company_id: number;
  employee_id: number;
  code: string;
  kind: string;
  start_date: string;
  end_date?: string | null;
  basic_salary?: string | null;
  status: string;
  notes?: string | null;
  created_at: string;
}
export interface HrDocument extends ORMModel {
  company_id: number;
  employee_id: number;
  doc_type: string;
  title: string;
  issue_date?: string | null;
  expiry_date: string | null;
  has_file: boolean;
  file_name?: string | null;
  notes?: string | null;
  created_at: string;
}
export interface HrEmployeeMove extends ORMModel {
  company_id: number;
  employee_id: number;
  move_type: string;
  effective_date: string;
  to_department_id?: number | null;
  to_department_name?: string | null;
  to_job_title_id?: number | null;
  to_job_title_name?: string | null;
  from_salary?: string | null;
  to_salary?: string | null;
  reason?: string | null;
  created_at: string;
}
export interface HrShift extends ORMModel {
  company_id: number;
  name: string;
  start_time: string;
  end_time: string;
  grace_minutes: number;
  cross_midnight: boolean;
  is_active: boolean;
  created_at: string;
}
export interface HrShiftAssignment extends ORMModel {
  company_id: number;
  employee_id: number;
  employee_name?: string | null;
  shift_id: number;
  shift_name?: string | null;
  created_at: string;
}
export interface HrAttendance extends ORMModel {
  company_id: number;
  employee_id: number;
  employee_name?: string | null;
  employee_code?: string | null;
  work_date: string;
  status: string;
  check_in?: string | null;
  check_out?: string | null;
  late_minutes: number;
  overtime_minutes: number;
  source: string;
  notes?: string | null;
  created_at: string;
}
export interface HrHoliday extends ORMModel {
  company_id: number;
  name: string;
  holiday_date: string;
  notes?: string | null;
  created_at: string;
}
export interface HrLeaveType extends ORMModel {
  company_id: number;
  name: string;
  days_per_year: string;
  is_paid: boolean;
  carry_over_days: string;
  is_active: boolean;
  created_at: string;
}
export interface HrLeaveRequest extends ORMModel {
  approval_level: number;
  company_id: number;
  employee_id: number;
  employee_name?: string | null;
  employee_code?: string | null;
  leave_type_id: number;
  leave_type_name?: string | null;
  from_date: string;
  to_date: string;
  days: string;
  status: string;
  reason?: string | null;
  decision_note?: string | null;
  decided_at?: string | null;
  created_at: string;
}
export interface HrLeaveBalance extends ORMModel {
  company_id: number;
  employee_id: number;
  employee_name?: string | null;
  employee_code?: string | null;
  leave_type_id: number;
  leave_type_name?: string | null;
  year: number;
  entitled_days: string;
  carried_days: string;
  used_days: string;
  remaining_days: string;
}
export interface HrSalaryComponent extends ORMModel {
  company_id: number;
  employee_id: number;
  employee_name?: string | null;
  category: string;
  name: string;
  amount_mode: string;
  fixed_amount?: string | null;
  percent_value?: string | null;
  is_active: boolean;
  notes?: string | null;
  created_at: string;
}
export interface HrPayrollRun extends ORMModel {
  company_id: number;
  year: number;
  month: number;
  status: string;
  note?: string | null;
  employees_count: number;
  total_gross: string;
  total_deductions: string;
  total_net: string;
  journal_entry_id?: number | null;
  posted_at?: string | null;
  created_at: string;
  /** سند الصرف النقدي (مشتق من وجود سند غير ملغي بمرجع HRPAY-{id}) — null = لم يُصرف */
  paid_payment_id?: number | null;
}
export interface HrPayslipLine extends ORMModel {
  company_id: number;
  payslip_id: number;
  category: string;
  name: string;
  amount: string;
  notes?: string | null;
}
export interface HrPayslip extends ORMModel {
  company_id: number;
  run_id: number;
  employee_id: number;
  employee_name?: string | null;
  employee_code?: string | null;
  base_salary: string;
  absent_days: number;
  unpaid_leave_days: string;
  absence_deduction: string;
  total_earnings: string;
  total_deductions: string;
  net_pay: string;
  notes?: string | null;
}
export interface HrAdvance extends ORMModel {
  company_id: number;
  employee_id: number;
  employee_name?: string | null;
  employee_code?: string | null;
  amount: string;
  installments_count: number;
  start_year: number;
  start_month: number;
  status: string;
  notes?: string | null;
  created_at: string;
}
export interface HrSettlement extends ORMModel {
  company_id: number;
  employee_id: number;
  employee_name?: string | null;
  employee_code?: string | null;
  termination_date: string;
  service_days: number;
  service_years: string;
  eosb_days: string;
  eosb_amount: string;
  unused_leave_days: string;
  unused_leave_amount: string;
  advances_remaining: string;
  total_due: string;
  note?: string | null;
  created_at: string;
}
export interface HrAttendanceCorrection extends ORMModel {
  company_id: number;
  employee_id: number;
  employee_name?: string | null;
  employee_code?: string | null;
  work_date: string;
  requested_check_in?: string | null;
  requested_check_out?: string | null;
  reason: string;
  status: string;
  decision_note?: string | null;
  applied_attendance_id?: number | null;
  decided_at?: string | null;
  created_at: string;
}
export interface HrMePayslip extends ORMModel {
  run_id: number;
  year: number;
  month: number;
  run_status: string;
  base_salary: string;
  total_earnings: string;
  total_deductions: string;
  net_pay: string;
}
export interface HrJobPosting extends ORMModel {
  company_id: number;
  code: string;
  title: string;
  department_name?: string | null;
  branch_name?: string | null;
  openings: number;
  employment_type: string;
  description?: string | null;
  status: string;
  hired_count: number;
  closed_at?: string | null;
  created_at: string;
}
export interface HrApplicant extends ORMModel {
  company_id: number;
  posting_id: number;
  posting_title?: string | null;
  posting_code?: string | null;
  full_name: string;
  email: string;
  phone?: string | null;
  source?: string | null;
  resume_text?: string | null;
  stage: string;
  rating?: number | null;
  note?: string | null;
  hired_employee_id?: number | null;
  decided_at?: string | null;
  created_at: string;
}
export interface HrReviewCycle extends ORMModel {
  company_id: number;
  name: string;
  period_start: string;
  period_end: string;
  status: string;
  closed_at?: string | null;
  created_at: string;
}
export interface HrReview extends ORMModel {
  company_id: number;
  cycle_id: number;
  employee_id: number;
  employee_name?: string | null;
  employee_code?: string | null;
  quality: number;
  commitment: number;
  teamwork: number;
  initiative: number;
  score: string;
  comment?: string | null;
  reviewed_by?: number | null;
  reviewed_at: string;
}
export interface HrTraining extends ORMModel {
  company_id: number;
  code: string;
  title: string;
  provider?: string | null;
  location?: string | null;
  from_date: string;
  to_date: string;
  cost: string;
  notes?: string | null;
  enrollments_count: number;
  created_at: string;
}
export interface HrEnrollment extends ORMModel {
  company_id: number;
  training_id: number;
  training_title?: string | null;
  employee_id: number;
  employee_name?: string | null;
  employee_code?: string | null;
  status: string;
  completed_at?: string | null;
  certificate_note?: string | null;
  created_at: string;
}
export interface HrAnalytics {
  attendance: any;
  leaves: any;
  turnover: any;
  payroll: any;
  recruiting: any;
  talent: any;
}

export type EmployeeStatus = string;
export type ApplicantStage = string;

export type HrSummary = Record<string, number>;

export interface HrMeProfile extends HrEmployee {
  username?: string;
  role?: string;
}
