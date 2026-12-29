/**
 * TypeScript API contracts for Phase 3D-3c Historical AR & AP Aging reports.
 * Contract types only — no UI pages, hooks, or components.
 * Monetary fields are exact 2-decimal strings (never floating-point numbers).
 */

export type AgingDomain = "ar" | "ap";

export type AgingBucket =
  | "current"
  | "1_30"
  | "31_60"
  | "61_90"
  | "91_plus"
  | "unclassified"
  | "negative_balance";

export interface AgingTotalsRead {
  currency: string;
  current_amount: string;
  bucket_1_30_amount: string;
  bucket_31_60_amount: string;
  bucket_61_90_amount: string;
  bucket_91_plus_amount: string;
  unclassified_amount: string;
  negative_balance_amount: string;
  total_outstanding: string;
  unapplied_advance: string;
  document_count: number;
  unclassified_count: number;
  negative_balance_count: number;
  has_anomalies: boolean;
}

export interface AgingReconciliationBridgeRead {
  control_account_id: string;
  control_account_code: string;
  control_account_name: string;
  aging_subledger_total: string;
  full_subledger_total: string;
  orphan_notes_adjustment: string;
  gl_module_posted: string;
  gl_payments_module_posted: string;
  gl_manual_or_other: string;
  gl_control_balance: string;
  variance: string;
  is_reconciled: boolean;
  advance_account_id: string | null;
  advance_account_code: string | null;
  advance_account_name: string | null;
  advance_subledger_total: string;
  advance_gl_payments_module_posted: string;
  advance_gl_manual_or_other: string;
  advance_gl_balance: string;
  advance_variance: string;
  advance_is_reconciled: boolean;
  has_manual_gl_activity: boolean;
}

export interface AgingPartySummaryRead {
  party_id: string;
  party_code: string | null;
  party_name: string;
  currency: string;
  current_amount: string;
  bucket_1_30_amount: string;
  bucket_31_60_amount: string;
  bucket_61_90_amount: string;
  bucket_91_plus_amount: string;
  unclassified_amount: string;
  negative_balance_amount: string;
  total_outstanding: string;
  unapplied_advance: string;
  document_count: number;
  unclassified_count: number;
  negative_balance_count: number;
  oldest_due_date: string | null;
}

export interface AgingSummaryReportRead {
  domain: AgingDomain;
  as_of_date: string;
  org_timezone: string;
  currency: string;
  is_filtered: boolean;
  items: AgingPartySummaryRead[];
  totals: AgingTotalsRead;
  reconciliation: AgingReconciliationBridgeRead | null;
  total_parties: number;
  limit: number;
  offset: number;
}

export interface AgingDocumentDetailRead {
  document_id: string;
  document_number: string | null;
  external_reference: string | null;
  party_id: string;
  party_code: string | null;
  party_name: string;
  accounting_date: string;
  due_date: string | null;
  currency: string;
  original_amount: string;
  increasing_notes_amount: string;
  decreasing_notes_amount: string;
  net_note_adjustments: string;
  net_applied_amount: string;
  outstanding_amount: string;
  days_overdue: number | null;
  bucket: AgingBucket;
  as_of_date: string;
}

export interface AgingDetailReportRead {
  domain: AgingDomain;
  as_of_date: string;
  org_timezone: string;
  currency: string;
  items: AgingDocumentDetailRead[];
  totals: AgingTotalsRead;
  total_documents: number;
  limit: number;
  offset: number;
}
