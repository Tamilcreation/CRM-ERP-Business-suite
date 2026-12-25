export interface ArListResponse<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export type TaxRateListRead = ArListResponse<TaxRateRead>;
export type ArInvoiceListRead = ArListResponse<ArInvoiceRead>;
export type ArNoteListRead = ArListResponse<ArNoteRead>;

export type TaxRegime = "gst" | "generic" | "exempt" | "nil_rated" | "non_gst";

export type InvoiceStatus = "draft" | "issued" | "void";

export type InvoicePriceMode = "exclusive" | "inclusive";

export type SupplyType = "intra_state" | "inter_state" | "non_gst";

export type EinvoiceApplicability = "unknown" | "applicable" | "not_applicable";

export type InvoiceRoundingMode = "none" | "rupee_nearest";

export type NoteType = "credit_note" | "debit_note";

export type NoteReasonCode =
  | "sales_return"
  | "price_correction"
  | "deficient_service"
  | "tax_correction"
  | "additional_charge"
  | "other";

export type TaxRegistrationType =
  | "registered"
  | "unregistered"
  | "composition"
  | "sez"
  | "overseas";

// --- Tax Rates ---

export interface TaxRateListParams {
  q?: string;
  tax_regime?: TaxRegime;
  is_active?: boolean;
  limit?: number;
  offset?: number;
}

export interface TaxRateCreatePayload {
  code: string;
  name: string;
  tax_regime: TaxRegime;
  rate_pct: string;
  cgst_rate_pct?: string;
  sgst_rate_pct?: string;
  igst_rate_pct?: string;
  output_cgst_account_id?: string | null;
  output_sgst_account_id?: string | null;
  output_igst_account_id?: string | null;
  input_cgst_account_id?: string | null;
  input_sgst_account_id?: string | null;
  input_igst_account_id?: string | null;
  effective_from: string;
  effective_to?: string | null;
  is_reverse_charge_eligible?: boolean;
  is_active?: boolean;
}

export interface TaxRateUpdatePayload {
  expected_version: number;
  name?: string | null;
  tax_regime?: TaxRegime | null;
  rate_pct?: string | null;
  cgst_rate_pct?: string | null;
  sgst_rate_pct?: string | null;
  igst_rate_pct?: string | null;
  output_cgst_account_id?: string | null;
  output_sgst_account_id?: string | null;
  output_igst_account_id?: string | null;
  input_cgst_account_id?: string | null;
  input_sgst_account_id?: string | null;
  input_igst_account_id?: string | null;
  effective_from?: string | null;
  effective_to?: string | null;
  is_reverse_charge_eligible?: boolean | null;
  is_active?: boolean | null;
}

export interface TaxRateRead {
  id: string;
  code: string;
  name: string;
  tax_regime: string;
  rate_pct: string;
  cgst_rate_pct: string;
  sgst_rate_pct: string;
  igst_rate_pct: string;
  output_cgst_account_id: string | null;
  output_sgst_account_id: string | null;
  output_igst_account_id: string | null;
  input_cgst_account_id: string | null;
  input_sgst_account_id: string | null;
  input_igst_account_id: string | null;
  effective_from: string;
  effective_to: string | null;
  is_reverse_charge_eligible: boolean;
  is_active: boolean;
  version: number;
  created_at: string;
  updated_at: string;
}

// --- AR Invoices ---

export interface ArInvoiceListParams {
  q?: string;
  status?: InvoiceStatus;
  crm_account_id?: string;
  sales_order_id?: string;
  date_from?: string;
  date_to?: string;
  limit?: number;
  offset?: number;
}

export interface ArInvoiceExportParams {
  status?: InvoiceStatus;
  date_from?: string;
  date_to?: string;
}

export interface ArInvoiceLineInputPayload {
  sales_order_line_id?: string | null;
  product_id?: string | null;
  revenue_account_id?: string | null;
  tax_rate_id?: string | null;
  description: string;
  product_type?: "good" | "service";
  hsn_sac_code?: string | null;
  unit_of_measure?: string;
  quantity: string;
  unit_price: string;
  discount_pct?: string;
}

export interface ArInvoiceCreatePayload {
  crm_account_id: string;
  contact_id?: string | null;
  branch_id?: string | null;
  invoice_date: string;
  due_date: string;
  currency?: string | null;
  price_mode?: InvoicePriceMode | null;
  series_prefix?: string | null;
  reverse_charge?: boolean;
  shipping_address?: Record<string, unknown> | null;
  place_of_supply_state_code?: string | null;
  place_of_supply_rule?: string | null;
  place_of_supply_override_reason?: string | null;
  notes?: string | null;
  lines: ArInvoiceLineInputPayload[];
}

export interface ArInvoiceFromOrderLinePayload {
  sales_order_line_id: string;
  quantity: string;
  tax_rate_id?: string | null;
  revenue_account_id?: string | null;
}

export interface ArInvoiceFromOrderPayload {
  branch_id?: string | null;
  invoice_date: string;
  due_date: string;
  price_mode?: InvoicePriceMode | null;
  series_prefix?: string | null;
  shipping_address?: Record<string, unknown> | null;
  place_of_supply_state_code?: string | null;
  place_of_supply_rule?: string | null;
  place_of_supply_override_reason?: string | null;
  notes?: string | null;
  lines?: ArInvoiceFromOrderLinePayload[] | null;
}

export interface ArInvoiceUpdatePayload {
  expected_version: number;
  branch_id?: string | null;
  contact_id?: string | null;
  invoice_date?: string | null;
  due_date?: string | null;
  price_mode?: InvoicePriceMode | null;
  series_prefix?: string | null;
  reverse_charge?: boolean | null;
  shipping_address?: Record<string, unknown> | null;
  place_of_supply_state_code?: string | null;
  place_of_supply_rule?: string | null;
  place_of_supply_override_reason?: string | null;
  notes?: string | null;
  lines?: ArInvoiceLineInputPayload[] | null;
}

export interface ArIssuePayload {
  expected_version: number;
  closed_period_override_reason?: string | null;
}

export interface ArVoidPayload {
  expected_version: number;
  void_date: string;
  reason: string;
  closed_period_override_reason?: string | null;
}

export interface ArInvoiceLineRead {
  id: string;
  line_number: number;
  sales_order_line_id: string | null;
  product_id: string | null;
  revenue_account_id: string;
  tax_rate_id: string | null;
  sku_snapshot: string | null;
  description: string;
  product_type_snapshot: string;
  hsn_sac_code_snapshot: string | null;
  unit_of_measure: string;
  quantity: string;
  unit_price: string;
  discount_pct: string;
  line_gross: string;
  discount_amount: string;
  taxable_amount: string;
  tax_regime_snapshot: string;
  tax_rate_pct_snapshot: string;
  cgst_rate_pct_snapshot: string;
  sgst_rate_pct_snapshot: string;
  igst_rate_pct_snapshot: string;
  cgst_amount: string;
  sgst_amount: string;
  igst_amount: string;
  tax_amount: string;
  line_total: string;
}

export interface ArInvoiceRead {
  id: string;
  invoice_number: string | null;
  series_prefix: string;
  status: string;
  crm_account_id: string;
  customer_name_snapshot: string | null;
  sales_order_id: string | null;
  branch_id: string | null;
  fiscal_year_id: string | null;
  fiscal_period_id: string | null;
  journal_entry_id: string | null;
  reversal_journal_entry_id: string | null;
  invoice_date: string;
  due_date: string;
  currency: string;
  supply_type: string;
  price_mode: string;
  is_b2b: boolean;
  reverse_charge: boolean;
  place_of_supply_state_code: string | null;
  place_of_supply_rule: string | null;
  taxable_subtotal: string;
  discount_total: string;
  cgst_total: string;
  sgst_total: string;
  igst_total: string;
  tax_total: string;
  round_off_amount: string;
  grand_total: string;
  amount_paid: string;
  issued_at: string | null;
  void_date: string | null;
  voided_at: string | null;
  void_reason: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface ArInvoiceDetailRead extends ArInvoiceRead {
  contact_id: string | null;
  place_of_supply_override_reason: string | null;
  supplier_legal_name_snapshot: string | null;
  supplier_gstin_snapshot: string | null;
  supplier_state_code_snapshot: string | null;
  supplier_address_snapshot: Record<string, unknown> | null;
  customer_gstin_snapshot: string | null;
  customer_tax_reg_type_snapshot: string | null;
  customer_state_code_snapshot: string | null;
  billing_address_snapshot: Record<string, unknown> | null;
  shipping_address_snapshot: Record<string, unknown> | null;
  einvoice_irn: string | null;
  einvoice_ack_no: string | null;
  einvoice_ack_at: string | null;
  einvoice_status: string | null;
  eway_bill_number: string | null;
  creator_membership_id: string;
  issued_by_membership_id: string | null;
  voided_by_membership_id: string | null;
  closed_period_override_reason: string | null;
  notes: string | null;
  lines: ArInvoiceLineRead[];
}

// --- AR Credit / Debit Notes ---

export interface ArNoteListParams {
  note_type?: NoteType;
  status?: InvoiceStatus;
  original_invoice_id?: string;
  limit?: number;
  offset?: number;
}

export interface ArNoteLineInputPayload {
  original_invoice_line_id: string;
  quantity: string;
  unit_price?: string | null;
  description?: string | null;
}

export interface ArNoteCreatePayload {
  note_type: NoteType;
  original_invoice_id: string;
  note_date: string;
  series_prefix?: string | null;
  reason_code: NoteReasonCode;
  reason_text: string;
  notes?: string | null;
  lines: ArNoteLineInputPayload[];
}

export interface ArNoteUpdatePayload {
  expected_version: number;
  note_date?: string | null;
  series_prefix?: string | null;
  reason_code?: NoteReasonCode | null;
  reason_text?: string | null;
  notes?: string | null;
  lines?: ArNoteLineInputPayload[] | null;
}

export interface ArNoteLineRead {
  id: string;
  line_number: number;
  original_invoice_line_id: string;
  revenue_account_id: string;
  tax_rate_id: string | null;
  description: string;
  hsn_sac_code_snapshot: string | null;
  quantity: string;
  unit_price: string;
  taxable_amount: string;
  tax_regime_snapshot: string;
  tax_rate_pct_snapshot: string;
  cgst_rate_pct_snapshot: string;
  sgst_rate_pct_snapshot: string;
  igst_rate_pct_snapshot: string;
  cgst_amount: string;
  sgst_amount: string;
  igst_amount: string;
  tax_amount: string;
  line_total: string;
}

export interface ArNoteRead {
  id: string;
  note_type: string;
  note_number: string | null;
  series_prefix: string;
  original_invoice_id: string;
  original_invoice_number_snapshot: string;
  original_invoice_date_snapshot: string;
  crm_account_id: string;
  fiscal_year_id: string | null;
  fiscal_period_id: string | null;
  journal_entry_id: string | null;
  reversal_journal_entry_id: string | null;
  status: string;
  note_date: string;
  currency: string;
  supply_type: string;
  place_of_supply_rule: string | null;
  place_of_supply_state_code: string | null;
  reason_code: string;
  reason_text: string;
  sec_34_time_limit_exceeded: boolean;
  taxable_subtotal: string;
  cgst_total: string;
  sgst_total: string;
  igst_total: string;
  tax_total: string;
  round_off_amount: string;
  grand_total: string;
  issued_at: string | null;
  void_date: string | null;
  voided_at: string | null;
  void_reason: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface ArNoteDetailRead extends ArNoteRead {
  creator_membership_id: string;
  issued_by_membership_id: string | null;
  voided_by_membership_id: string | null;
  closed_period_override_reason: string | null;
  notes: string | null;
  lines: ArNoteLineRead[];
}

// --- AR Control Reconciliation ---

export interface ArControlReconciliationRead {
  as_of_date: string;
  currency: string;
  ar_control_account_id: string;
  ar_control_account_code: string;
  ar_control_account_name: string;
  issued_invoices_total: string;
  issued_debit_notes_total: string;
  issued_credit_notes_total: string;
  subledger_balance: string;
  net_applied_receipts: string;
  gl_control_balance: string;
  ar_module_posted: string;
  payments_module_posted: string;
  manual_or_other: string;
  variance: string;
  is_reconciled: boolean;
}
