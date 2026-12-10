export type RoleType = 'ADMIN' | 'AUDITOR' | 'FATURISTA' | 'LEITOR';

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: RoleType;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_at: string;
  user: User;
}

export interface UserSessionInfo {
  jti: string;
  ip_address: string | null;
  user_agent: string | null;
  expires_at: string;
  revoked_at: string | null;
  created_at: string;
  is_current: boolean;
}

export interface RecentValidationItem {
  id: string;
  operator_registration_number?: string | null;
  operator_name?: string | null;
  original_filename: string;
  detected_tiss_version: string | null;
  message_type: string;
  guide_type: string | null;
  guides_count: number;
  informed_total_value: string | null;
  status: 'APROVADO' | 'APROVADO_COM_ALERTAS' | 'REPROVADO';
  critical_errors_count: number;
  structural_errors_count: number;
  warnings_count: number;
  imported_at: string;
}

export interface ValidationSummary extends RecentValidationItem {
  file_size_bytes: number;
  file_sha256: string;
  encoding_detected: string;
  is_purged: boolean;
  batch_id: string | null;
  schema_version_used: string | null;
  tuss_competence_used: string | null;
  lot_number: string | null;
  calculated_total_value: string | null;
  all_checks_executed: boolean;
  infos_count: number;
}

export interface PaginatedValidations {
  total: number;
  page: number;
  page_size: number;
  items: ValidationSummary[];
}

export interface DashboardSummary {
  total_xml_analyzed: number;
  xml_approved: number;
  xml_with_warnings: number;
  xml_with_errors: number;
  conformity_percentage: number;
  total_guides_analyzed: number;
  total_informed_value: string;
  latest_tiss_version: string | null;
  latest_tiss_competence: string | null;
  last_tuss_update_at: string | null;
  last_tuss_competence: string | null;
  active_tuss_terms_tables: number;
  last_ans_check_at: string | null;
  last_ans_check_status: string | null;
  pending_ans_approvals: number;
  findings_by_category: Array<{ category: string; count: number }>;
  validations_by_version: Array<{ version: string; count: number }>;
  recent_validations: RecentValidationItem[];
}

export interface ValidationFinding {
  id: string;
  code: string;
  category: string;
  severity: 'ERRO_CRITICO' | 'ERRO_ESTRUTURAL' | 'ALERTA' | 'INFORMACAO';
  guide_number: string | null;
  field_name: string | null;
  xpath: string | null;
  xml_line: number | null;
  xml_column: number | null;
  rule_violated: string;
  description: string;
  explanation: string;
  suggested_fix: string;
  normative_reference: string;
}

export interface ValidationGuideSummary {
  id: string;
  guide_number: string;
  operator_guide_number: string | null;
  guide_type: string;
  beneficiary_card_masked: string | null;
  execution_date: string | null;
  procedures_count: number;
  informed_procedures_value: string;
  informed_dailies_value: string;
  informed_fees_value: string;
  informed_materials_value: string;
  informed_medications_value: string;
  informed_opme_value: string;
  informed_gases_value: string;
  informed_total_value: string;
  calculated_total_value: string;
  has_divergence: boolean;
  findings_count: number;
}

export interface ValidationJobDetail {
  id: string;
  batch_id: string | null;
  operator_registration_number: string | null;
  operator_name: string | null;
  original_filename: string;
  file_size_bytes: number;
  file_sha256: string;
  encoding_detected: string;
  is_purged: boolean;
  retention_expires_at: string | null;
  detected_tiss_version: string | null;
  schema_version_used: string | null;
  tuss_competence_used: string | null;
  message_type: string;
  guide_type: string | null;
  lot_number: string | null;
  sender_identifier: string | null;
  receiver_identifier: string | null;
  guides_count: number;
  informed_total_value: string | null;
  calculated_total_value: string | null;
  status: 'APROVADO' | 'APROVADO_COM_ALERTAS' | 'REPROVADO';
  all_checks_executed: boolean;
  critical_errors_count: number;
  structural_errors_count: number;
  warnings_count: number;
  infos_count: number;
  imported_at: string;
  completed_at: string | null;
  has_suggested_copy: boolean;
  guides: ValidationGuideSummary[];
  findings: ValidationFinding[];
}
