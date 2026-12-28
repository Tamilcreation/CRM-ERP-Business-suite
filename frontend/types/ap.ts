export interface ApListResponse<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export type ApBillKind = "po_grn" | "po_service" | "standalone";

export type ApStandaloneClassification =
  | "expense"
  | "service"
  | "asset"
  | "legacy_pre_cutover_goods";

export type ApBillStatus = "draft" | "pending_approval" | "posted" | "void";

export type ApMatchStatus =
  | "not_applicable"
  | "matched"
  | "mismatch_pending_override"
  | "override_approved";

export type ApNoteType = "debit_note" | "credit_note";

export type ApNoteStatus = "draft" | "posted" | "void";

export type ApNoteReasonCode =
  | "purchase_return"
  | "price_correction"
  | "short_supply"
  | "tax_correction"
  | "additional_charge"
  | "other";

export type ItcEligibility = "eligible" | "ineligible" | "not_applicable";

export type ApPriceMode = "exclusive" | "inclusive";

export type ApBillListRead = ApListResponse<ApBillRead>;
export type ApNoteListRead = ApListResponse<ApNoteRead>;

// --- Supplier Bills ---

export interface ApBillListParams {
  status?: ApBillStatus;
  supplier_id?: string;
  purchase_order_id?: string;
  goods_receipt_id?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface ApBillExportParams {
  status?: ApBillStatus;
  supplier_id?: string;
  purchase_order_id?: string;
  goods_receipt_id?: string;
  q?: string;
}

export interface ApBillLineInputPayload {
  po_line_id?: string | null;
  grn_line_id?: string | null;
  debit_account_id?: string | null;
  tax_rate_id?: string | null;
  description: string;
  hsn_sac_code?: string | null;
  quantity: string;
  unit_price: string;
  discount_pct?: string;
  itc_eligibility?: ItcEligibility;
}

export interface ApBillCreatePayload {
  bill_kind: ApBillKind;
  standalone_classification?: ApStandaloneClassification | null;
  standalone_justification?: string | null;
  supplier_id: string;
  purchase_order_id?: string | null;
  branch_id?: string | null;
  supplier_invoice_number: string;
  supplier_invoice_date: string;
  posting_date: string;
  due_date: string;
  price_mode?: ApPriceMode;
  reverse_charge?: boolean;
  place_of_supply_state_code?: string | null;
  place_of_supply_override_reason?: string | null;
  notes?: string | null;
  lines: ApBillLineInputPayload[];
}

export interface ApBillUpdatePayload {
  expected_version: number;
  supplier_invoice_number?: string | null;
  supplier_invoice_date?: string | null;
  posting_date?: string | null;
  due_date?: string | null;
  price_mode?: ApPriceMode | null;
  reverse_charge?: boolean | null;
  standalone_classification?: ApStandaloneClassification | null;
  standalone_justification?: string | null;
  place_of_supply_state_code?: string | null;
  place_of_supply_override_reason?: string | null;
  notes?: string | null;
  lines?: ApBillLineInputPayload[] | null;
}

export interface ApBillFromGrnPayload {
  supplier_invoice_number: string;
  supplier_invoice_date: string;
  posting_date: string;
  due_date: string;
  price_mode?: ApPriceMode;
  notes?: string | null;
}

export interface ApMatchOverridePayload {
  expected_version: number;
  reason: string;
}

export interface ApPostPayload {
  expected_version: number;
  closed_period_override_reason?: string | null;
}

export interface ApVoidPayload {
  expected_version: number;
  void_date: string;
  reason: string;
  closed_period_override_reason?: string | null;
}

export interface ApBillLineRead {
  id: string;
  bill_id: string;
  line_number: number;
  po_line_id: string | null;
  grn_line_id: string | null;
  product_id: string | null;
  debit_account_id: string;
  tax_rate_id: string | null;
  description: string;
  hsn_sac_code_snapshot: string | null;
  quantity: string;
  unit_price: string;
  discount_pct: string;
  line_gross: string;
  discount_amount: string;
  taxable_amount: string;
  effective_unit_price: string;
  expected_unit_cost: string | null;
  grni_source: string | null;
  grni_amount: string;
  ppv_amount: string;
  itc_eligibility: string;
  cgst_rate_pct_snapshot: string;
  sgst_rate_pct_snapshot: string;
  igst_rate_pct_snapshot: string;
  cgst_amount: string;
  sgst_amount: string;
  igst_amount: string;
  tax_amount: string;
  line_total: string;
}

export interface ApBillRead {
  id: string;
  bill_number: string | null;
  series_prefix: string;
  bill_kind: ApBillKind;
  standalone_classification: string | null;
  standalone_justification: string | null;
  supplier_invoice_number: string;
  normalized_supplier_invoice_number: string;
  supplier_invoice_date: string;
  supplier_invoice_fy_code: string;
  posting_date: string;
  due_date: string;
  supplier_id: string;
  supplier_name_snapshot: string;
  purchase_order_id: string | null;
  branch_id: string | null;
  fiscal_year_id: string | null;
  fiscal_period_id: string | null;
  journal_entry_id: string | null;
  reversal_journal_entry_id: string | null;
  status: ApBillStatus;
  match_status: ApMatchStatus;
  match_override_reason: string | null;
  currency: string;
  supply_type: string;
  price_mode: string;
  reverse_charge: boolean;
  place_of_supply_state_code: string | null;
  taxable_subtotal: string;
  discount_total: string;
  cgst_total: string;
  sgst_total: string;
  igst_total: string;
  tax_total: string;
  eligible_itc_total: string;
  ineligible_itc_total: string;
  ppv_total: string;
  round_off_amount: string;
  grand_total: string;
  amount_paid: string;
  posted_at: string | null;
  void_date: string | null;
  voided_at: string | null;
  void_reason: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface ApBillDetailRead extends ApBillRead {
  creator_membership_id: string;
  posted_by_membership_id: string | null;
  voided_by_membership_id: string | null;
  match_override_by_membership_id: string | null;
  match_override_at: string | null;
  notes: string | null;
  lines: ApBillLineRead[];
}

export interface ApBillLineMatchDetailRead {
  bill_line_id: string;
  line_number: number;
  description: string;
  po_line_id: string | null;
  grn_line_id: string | null;
  current_bill_qty: string;
  bill_unit_price: string;
  bill_discount_pct: string;
  bill_effective_unit_price: string;
  stored_expected_unit_cost: string | null;
  stored_grni_source: string | null;
  stored_grni_amount: string;
  stored_ppv_amount: string;
  availability_status:
    | "available"
    | "not_applicable"
    | "historical_mismatch"
    | "unavailable";
  availability_message: string | null;
  po_qty: string | null;
  po_effective_unit_cost: string | null;
  grn_id: string | null;
  grn_number: string | null;
  grn_qty_received: string | null;
  grn_returned_qty: string | null;
  grni_pool_kind: "post_cutover" | "opening_seeded" | "legacy_unposted" | null;
  grni_credit_amount: string | null;
  previously_billed_qty: string | null;
  current_draft_qty: string | null;
  remaining_billable_qty: string | null;
  pending_credit_qty: string | null;
  over_billed_qty: string | null;
  price_variance_per_unit: string | null;
  price_variance_pct: string | null;
  price_within_tolerance: boolean | null;
  qty_within_limit: boolean | null;
}

export interface ApBillMatchDetailsRead {
  bill_id: string;
  bill_number: string | null;
  bill_kind: ApBillKind;
  bill_status: ApBillStatus;
  purchase_order_id: string | null;
  po_number: string | null;
  currency: string;
  match_status: ApMatchStatus;
  match_override_reason: string | null;
  match_override_by_membership_id: string | null;
  match_override_at: string | null;
  price_tolerance_pct: string;
  lines: ApBillLineMatchDetailRead[];
}

// --- AP Debit & Credit Notes (Buyer perspective: DN reduces AP, CN increases AP) ---

export interface ApNoteListParams {
  note_type?: ApNoteType;
  status?: ApNoteStatus;
  original_bill_id?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface ApNoteExportParams {
  note_type?: ApNoteType;
  status?: ApNoteStatus;
  original_bill_id?: string;
  q?: string;
}

export interface ApNoteLineInputPayload {
  original_bill_line_id: string;
  grn_reversal_line_id?: string | null;
  is_quantity_settlement?: boolean;
  offset_account_id?: string | null;
  tax_rate_id?: string | null;
  description: string;
  hsn_sac_code?: string | null;
  quantity: string;
  unit_price: string;
  itc_eligibility?: ItcEligibility;
}

export interface ApNoteCreatePayload {
  note_type: ApNoteType;
  original_bill_id: string;
  supplier_note_number: string;
  supplier_note_date: string;
  posting_date: string;
  reason_code: ApNoteReasonCode;
  reason_text?: string | null;
  reverse_charge?: boolean;
  notes?: string | null;
  lines: ApNoteLineInputPayload[];
}

export interface ApNoteUpdatePayload {
  expected_version: number;
  supplier_note_number?: string | null;
  supplier_note_date?: string | null;
  posting_date?: string | null;
  reason_code?: ApNoteReasonCode | null;
  reason_text?: string | null;
  reverse_charge?: boolean | null;
  notes?: string | null;
  lines?: ApNoteLineInputPayload[] | null;
}

export interface ApNoteLineRead {
  id: string;
  note_id: string;
  line_number: number;
  original_bill_line_id: string;
  grn_reversal_line_id: string | null;
  is_quantity_settlement: boolean;
  offset_account_id: string;
  tax_rate_id: string | null;
  description: string;
  hsn_sac_code_snapshot: string | null;
  quantity: string;
  unit_price: string;
  taxable_amount: string;
  grni_amount: string;
  ppv_amount: string;
  itc_eligibility: string;
  cgst_rate_pct_snapshot: string;
  sgst_rate_pct_snapshot: string;
  igst_rate_pct_snapshot: string;
  cgst_amount: string;
  sgst_amount: string;
  igst_amount: string;
  tax_amount: string;
  line_total: string;
}

export interface ApNoteRead {
  id: string;
  note_number: string | null;
  series_prefix: string;
  note_type: ApNoteType;
  original_bill_id: string;
  supplier_id: string;
  supplier_note_number: string;
  normalized_supplier_note_number: string;
  supplier_note_date: string;
  supplier_note_fy_code: string;
  posting_date: string;
  fiscal_year_id: string | null;
  fiscal_period_id: string | null;
  journal_entry_id: string | null;
  reversal_journal_entry_id: string | null;
  status: ApNoteStatus;
  reason_code: string;
  reason_text: string | null;
  restores_qty: boolean;
  currency: string;
  supply_type: string;
  taxable_subtotal: string;
  cgst_total: string;
  sgst_total: string;
  igst_total: string;
  tax_total: string;
  eligible_itc_total: string;
  ineligible_itc_total: string;
  ppv_total: string;
  round_off_amount: string;
  grand_total: string;
  posted_at: string | null;
  void_date: string | null;
  voided_at: string | null;
  void_reason: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface ApNoteDetailRead extends ApNoteRead {
  creator_membership_id: string;
  posted_by_membership_id: string | null;
  voided_by_membership_id: string | null;
  notes: string | null;
  lines: ApNoteLineRead[];
}

// --- Reconciliations & Supplier Outstanding ---

export interface ApControlReconciliationRead {
  as_of_date: string;
  currency: string;
  ap_account_id: string;
  ap_account_code: string;
  bills_total: string;
  credit_notes_total: string;
  debit_notes_total: string;
  net_applied_payments: string;
  subledger_balance: string;
  gl_ap_module_posted: string;
  gl_payments_module_posted: string;
  gl_manual_or_other: string;
  gl_control_balance: string;
  variance: string;
  is_reconciled: boolean;
}

export interface GrniControlReconciliationRead {
  as_of_date: string;
  currency: string;
  grni_account_id: string;
  grni_account_code: string;
  opening_seeded_grni: string;
  post_cutover_grn_credits: string;
  unbilled_rts_debits: string;
  billed_rts_pending_debits: string;
  posted_bill_grni_debits: string;
  posted_return_note_credits: string;
  subledger_grni_balance: string;
  gl_procurement_ap_posted: string;
  gl_manual_or_other: string;
  gl_grni_balance: string;
  variance: string;
  unexplained_residuals: string[];
  is_reconciled: boolean;
}

export interface SupplierOutstandingRead {
  supplier_id: string;
  as_of_date: string;
  currency: string;
  posted_bills_total: string;
  posted_credit_notes_total: string;
  posted_debit_notes_total: string;
  amount_paid: string;
  outstanding_balance: string;
  available_supplier_advance: string;
}
