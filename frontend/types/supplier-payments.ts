// Strictly synchronized with docs/api/openapi.json (Phase 3D-3b Supplier Payments).

import type { PaymentMethod, PaymentStatus } from "@/types/payments";

export interface SupplierPaymentsSettingsRead {
  supplier_payments_enabled: boolean;
  supplier_payments_activated_at: string | null;
  supplier_payments_default_advance_account_id: string | null;
  supplier_payments_allow_self_post: boolean;
  functional_currency: string | null;
  receipts_enabled?: boolean;
}

export interface SupplierPaymentsActivatePayload {
  default_advance_account_id?: string | null;
  allow_self_post?: boolean | null;
}

export interface SupplierPaymentAllocationInputPayload {
  bill_id: string;
  amount: string;
  expected_settlement_version?: number | null;
}

export interface SupplierPaymentCreatePayload {
  supplier_id: string;
  payment_account_id: string;
  effective_date: string;
  method: PaymentMethod;
  gross_amount: string;
  raw_reference?: string | null;
  canonical_transaction_id?: string | null;
  cash_voucher_no?: string | null;
  evidence_ref?: string | null;
  memo?: string | null;
  initial_allocations?: SupplierPaymentAllocationInputPayload[];
}

export interface SupplierPaymentUpdatePayload {
  expected_version: number;
  payment_account_id?: string | null;
  effective_date?: string | null;
  method?: PaymentMethod | null;
  gross_amount?: string | null;
  raw_reference?: string | null;
  canonical_transaction_id?: string | null;
  cash_voucher_no?: string | null;
  evidence_ref?: string | null;
  memo?: string | null;
  initial_allocations?: SupplierPaymentAllocationInputPayload[] | null;
}

export interface SupplierPaymentVersionActionPayload {
  expected_version: number;
}

export interface SupplierPaymentRejectPayload {
  expected_version: number;
  reason: string;
}

export interface SupplierPaymentPostPayload {
  expected_version: number;
  confirm_unallocated_advance?: boolean;
  closed_period_override_reason?: string | null;
}

export interface SupplierPaymentAllocatePayload {
  expected_version: number;
  effective_date: string;
  allocations: SupplierPaymentAllocationInputPayload[];
  reason?: string | null;
  closed_period_override_reason?: string | null;
}

export interface SupplierPaymentUnapplyPayload {
  expected_version: number;
  effective_date: string;
  reason: string;
  expected_settlement_version?: number | null;
  closed_period_override_reason?: string | null;
}

export interface SupplierPaymentReversePayload {
  expected_version: number;
  effective_date: string;
  reason: string;
  closed_period_override_reason?: string | null;
}

export interface SupplierPaymentEventRead {
  id: string;
  event_kind: string;
  batch_id: string;
  batch_ordinal: number;
  payment_sequence: number;
  effective_date: string;
  advance_delta: string;
  journal_entry_id: string;
  original_event_id: string | null;
  reason: string | null;
  actor_membership_id: string;
  created_at: string;
}

export interface SupplierPaymentAllocationRead {
  id: string;
  event_id: string;
  payment_id: string;
  allocation_kind: string;
  bill_id: string;
  amount: string;
  original_allocation_id: string | null;
  is_unapplied: boolean;
  effective_date: string;
  journal_entry_id: string;
  created_at: string;
}

export interface SupplierPaymentRead {
  id: string;
  direction: string;
  payment_number: string | null;
  fy_code: string | null;
  supplier_id: string;
  payment_account_id: string;
  advance_account_id: string;
  currency: string;
  gross_amount: string;
  allocated_amount: string;
  available_advance: string;
  effective_date: string;
  method: string;
  raw_reference: string | null;
  canonical_transaction_id: string | null;
  cash_voucher_no: string | null;
  evidence_ref: string | null;
  memo: string | null;
  status: string;
  version: number;
  posted_at: string | null;
  reversed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface SupplierPaymentDetailRead extends SupplierPaymentRead {
  maker_membership_id: string;
  last_editor_membership_id: string;
  submitted_by_membership_id: string | null;
  submitted_at: string | null;
  rejection_reason: string | null;
  posted_by_membership_id: string | null;
  reversed_by_membership_id: string | null;
  reversal_date: string | null;
  reversal_reason: string | null;
  bank_movement_id: string | null;
  pending_initial_allocations: Array<Record<string, string>>;
  events: SupplierPaymentEventRead[];
  allocations: SupplierPaymentAllocationRead[];
}

export interface SupplierPaymentListRead {
  items: SupplierPaymentRead[];
  total: number;
  limit: number;
  offset: number;
}

export interface ApOpenItemRead {
  bill_id: string;
  bill_number: string | null;
  supplier_id: string;
  supplier_invoice_number: string;
  posting_date: string;
  due_date: string | null;
  currency: string;
  gross_total: string;
  credit_notes_total: string;
  debit_notes_total: string;
  net_applied_payments: string;
  outstanding_amount: string;
  settlement_version: number;
}

export interface ApOpenItemListRead {
  as_of_date: string;
  items: ApOpenItemRead[];
  total: number;
}

export interface SupplierAdvancesReconciliationRead {
  as_of_date: string;
  currency: string;
  advance_account_id: string;
  advance_account_code: string;
  gross_effective_payments: string;
  net_applied_allocations: string;
  subledger_advance_balance: string;
  gl_payments_module_posted: string;
  gl_manual_or_other: string;
  gl_advance_balance: string;
  variance: string;
  is_reconciled: boolean;
}

export interface SupplierPaymentListParams {
  status?: PaymentStatus;
  supplier_id?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface SupplierPaymentExportParams {
  status?: PaymentStatus;
  supplier_id?: string;
  q?: string;
}
