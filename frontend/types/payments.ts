// Strictly synchronized with docs/api/openapi.json (Phase 3D-3a Customer Receipts).

export type PaymentMethod = "cash" | "bank_transfer" | "upi" | "card" | "cheque";
export type PaymentAccountKind = "cash" | "bank";
export type PaymentStatus = "draft" | "submitted" | "posted" | "reversed" | "cancelled";
export type PaymentEventKind = "post" | "apply" | "unapply" | "reverse";
export type AllocationKind = "apply" | "unapply";

export interface ReceiptsSettingsRead {
  receipts_enabled: boolean;
  receipts_activated_at: string | null;
  receipts_default_advance_account_id: string | null;
  receipts_allow_self_post: boolean;
  functional_currency: string | null;
  supplier_payments_enabled: boolean;
}

export interface ReceiptsActivatePayload {
  default_advance_account_id?: string | null;
  allow_self_post?: boolean | null;
}

export interface PaymentAccountCreatePayload {
  gl_account_id: string;
  account_kind: PaymentAccountKind;
  code: string;
  name: string;
  masked_label?: string | null;
  method_allowlist: PaymentMethod[];
  effective_from: string;
  effective_to?: string | null;
}

export interface PaymentAccountUpdatePayload {
  expected_version: number;
  name?: string | null;
  masked_label?: string | null;
  method_allowlist?: PaymentMethod[] | null;
  effective_to?: string | null;
  is_active?: boolean | null;
}

export interface PaymentAccountRead {
  id: string;
  gl_account_id: string;
  account_kind: string;
  code: string;
  name: string;
  masked_label: string | null;
  currency: string;
  method_allowlist: string[];
  effective_from: string;
  effective_to: string | null;
  is_active: boolean;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface PaymentAccountListRead {
  items: PaymentAccountRead[];
  total: number;
}

export interface ReceiptAllocationInputPayload {
  invoice_id: string;
  amount: string;
  expected_settlement_version?: number | null;
}

export interface ReceiptCreatePayload {
  crm_account_id: string;
  payment_account_id: string;
  effective_date: string;
  method: PaymentMethod;
  gross_amount: string;
  raw_reference?: string | null;
  canonical_transaction_id?: string | null;
  cash_voucher_no?: string | null;
  evidence_ref?: string | null;
  memo?: string | null;
  initial_allocations?: ReceiptAllocationInputPayload[];
}

export interface ReceiptUpdatePayload {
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
  initial_allocations?: ReceiptAllocationInputPayload[] | null;
}

export interface ReceiptVersionActionPayload {
  expected_version: number;
}

export interface ReceiptRejectPayload {
  expected_version: number;
  reason: string;
}

export interface ReceiptPostPayload {
  expected_version: number;
  confirm_unallocated_advance?: boolean;
  closed_period_override_reason?: string | null;
}

export interface ReceiptAllocatePayload {
  expected_version: number;
  effective_date: string;
  allocations: ReceiptAllocationInputPayload[];
  reason?: string | null;
  closed_period_override_reason?: string | null;
}

export interface ReceiptUnapplyPayload {
  expected_version: number;
  effective_date: string;
  reason: string;
  expected_settlement_version?: number | null;
  closed_period_override_reason?: string | null;
}

export interface ReceiptReversePayload {
  expected_version: number;
  effective_date: string;
  reason: string;
  closed_period_override_reason?: string | null;
}

export interface ReceiptEventRead {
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

export interface ReceiptAllocationRead {
  id: string;
  event_id: string;
  payment_id: string;
  allocation_kind: string;
  invoice_id: string;
  amount: string;
  original_allocation_id: string | null;
  is_unapplied: boolean;
  effective_date: string;
  journal_entry_id: string;
  created_at: string;
}

export interface ReceiptRead {
  id: string;
  direction: string;
  payment_number: string | null;
  fy_code: string | null;
  crm_account_id: string;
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

export interface ReceiptDetailRead extends ReceiptRead {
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
  events: ReceiptEventRead[];
  allocations: ReceiptAllocationRead[];
}

export interface ReceiptListRead {
  items: ReceiptRead[];
  total: number;
  limit: number;
  offset: number;
}

export interface ReceiptListParams {
  status?: PaymentStatus | "";
  crm_account_id?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface ReceiptExportParams {
  status?: PaymentStatus | "";
  crm_account_id?: string;
  q?: string;
}

export interface ArOpenItemRead {
  invoice_id: string;
  invoice_number: string | null;
  crm_account_id: string;
  invoice_date: string;
  due_date: string;
  currency: string;
  gross_total: string;
  debit_notes_total: string;
  credit_notes_total: string;
  net_applied_receipts: string;
  outstanding_amount: string;
  settlement_version: number;
}

export interface ArOpenItemListRead {
  as_of_date: string;
  items: ArOpenItemRead[];
  total: number;
}

export interface CustomerOutstandingRead {
  crm_account_id: string;
  as_of_date: string;
  currency: string;
  issued_invoices_total: string;
  issued_debit_notes_total: string;
  issued_credit_notes_total: string;
  net_applied_receipts: string;
  outstanding_receivable: string;
  available_customer_advance: string;
}

export interface CustomerAdvancesReconciliationRead {
  as_of_date: string;
  currency: string;
  advance_account_id: string;
  advance_account_code: string;
  gross_effective_receipts: string;
  net_applied_allocations: string;
  subledger_advance_balance: string;
  gl_payments_module_posted: string;
  gl_manual_or_other: string;
  gl_advance_balance: string;
  variance: string;
  is_reconciled: boolean;
}
