export type Role = "admin" | "manager" | "staff";

export interface User {
  id: number;
  username: string;
  employee_code?: string;
  full_name: string | null;
  role: Role;
  is_active: boolean;
  is_platform_admin: boolean;
  accounting_read_only?: boolean;
  created_at: string;
  branch_ids?: number[];
  warehouse_ids?: number[];
  department_id?: number | null;
  department_name?: string | null;
  all_branches?: boolean;
  permissions?: string[];
  active_company_id?: number | null;
  /** أقسام القائمة الجانبية المخفية بسحب صريح لكود nav.<section>.view */
  hidden_nav_sections?: string[];
}

export interface Company {
  id: number;
  name: string;
  code: string;
  max_warehouses_per_branch: number | null;
  max_safes_per_branch: number | null;
  max_branches: number | null;
  is_active: boolean;
  created_at: string;
  license_until?: string | null;
}

export interface Department {
  id: number;
  company_id: number;
  name: string;
  code: string;
  description: string | null;
  is_active: boolean;
  created_at: string;
}

export interface Branch {
  id: number;
  company_id: number;
  name: string;
  code: string;
  location: string | null;
  is_active: boolean;
  created_at: string;
}

export interface AuditEntry {
  id: number;
  created_at: string;
  username: string | null;
  action: string;
  entity: string;
  entity_id: number | null;
  summary: string | null;
}

// ===== إضافات يدوية (استرجاع) =====
export type ORMModel = { id: number };

export interface AccessSection extends ORMModel {
  code: string;
  name: string;
  description?: string | null;
  is_active?: boolean;
  is_system?: boolean;
  permission_codes: string[];
  permissions?: string[];
}

export interface CatalogPermission { code: string; action: string; label: string; is_dangerous?: boolean; is_field?: boolean }
export interface CatalogResource { resource: string; label: string; permissions: CatalogPermission[] }
export interface CatalogModule { module: string; label: string; resources: CatalogResource[] }

export interface PermissionOverride { code: string; effect: string; reason?: string | null; label?: string | null }
export interface UserPermissionDetail {
  user_id: number;
  company_id: number;
  section_id?: number | null;
  section_name?: string | null;
  section_ids: number[];
  section_names: string[];
  role: string;
  inherited: { code: string; label: string; source: string }[];
  overrides: PermissionOverride[];
  effective: string[];
}

// سجل الأخطاء الدائم (admin.errors.view)
export interface ErrorLogEntry {
  id: number;
  created_at: string;
  level: string;
  source: string;
  kind: string;
  path: string | null;
  method: string | null;
  status_code: number | null;
  company_id: number | null;
  user_id: number | null;
  username: string | null;
  exception_type: string | null;
  message: string | null;
  request_body: string | null;
  user_agent: string | null;
  fingerprint: string;
  traceback?: string;
}

export interface ErrorLogSummaryRow {
  fingerprint: string;
  kind: string;
  exception_type: string | null;
  path: string | null;
  count: number;
  last_seen: string;
  status_code: number | null;
  suggestion?: string;
}

// نماذج المستندات (admin.doctemplates.view)
export interface DocTemplateEntry {
  id: number;
  doc_type: string;
  name: string;
  layout: "classic" | "modern" | "compact" | string;
  config: {
    header_note?: string | null;
    footer_note?: string | null;
    show_signature?: boolean;
    accent?: string | null;
  };
  is_default: boolean;
  created_at: string;
}

export interface DocTemplateAssignmentRow {
  user_id: number;
  username: string;
  full_name: string | null;
  template_id: number | null;
}

export interface DocTypesResponse {
  doc_types: Record<string, string>;
  layouts: Record<string, string>;
}
