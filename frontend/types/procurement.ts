export interface SupplierRead {
  id: string;
  code: string;
  name: string;
  legal_name: string | null;
  email: string | null;
  phone: string | null;
  website: string | null;
  contact_name: string | null;
  contact_email: string | null;
  contact_phone: string | null;
  address: Record<string, unknown> | null;
  payment_terms_days: number;
  payment_terms_label: string | null;
  currency: string;
  tax_id: string | null;
  tax_registration_type: string | null;
  country_code: string | null;
  state_code: string | null;
  notes: string | null;
  is_active: boolean;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface SupplierCreatePayload {
  code: string;
  name: string;
  legal_name?: string | null;
  email?: string | null;
  phone?: string | null;
  website?: string | null;
  contact_name?: string | null;
  contact_email?: string | null;
  contact_phone?: string | null;
  address?: Record<string, unknown> | null;
  payment_terms_days?: number;
  payment_terms_label?: string | null;
  currency?: string | null;
  tax_id?: string | null;
  tax_registration_type?: string | null;
  country_code?: string | null;
  state_code?: string | null;
  notes?: string | null;
  is_active?: boolean;
}

export interface SupplierUpdatePayload {
  expected_version: number;
  code?: string | null;
  name?: string | null;
  legal_name?: string | null;
  email?: string | null;
  phone?: string | null;
  website?: string | null;
  contact_name?: string | null;
  contact_email?: string | null;
  contact_phone?: string | null;
  address?: Record<string, unknown> | null;
  payment_terms_days?: number | null;
  payment_terms_label?: string | null;
  currency?: string | null;
  tax_id?: string | null;
  tax_registration_type?: string | null;
  country_code?: string | null;
  state_code?: string | null;
  notes?: string | null;
  is_active?: boolean | null;
}

export interface SupplierListParams {
  limit?: number;
  offset?: number;
  is_active?: boolean;
  currency?: string;
  q?: string;
}

export interface PurchaseRequisitionLineInput {
  product_id: string;
  suggested_supplier_id?: string | null;
  quantity: string | number;
  estimated_unit_cost?: string | number;
  notes?: string | null;
}

export interface PurchaseRequisitionCreatePayload {
  warehouse_id?: string | null;
  currency?: string | null;
  needed_by_date?: string | null;
  justification?: string | null;
  lines: PurchaseRequisitionLineInput[];
}

export interface PurchaseRequisitionUpdatePayload {
  expected_version: number;
  warehouse_id?: string | null;
  currency?: string | null;
  needed_by_date?: string | null;
  justification?: string | null;
  lines?: PurchaseRequisitionLineInput[] | null;
}

export interface ProcurementVersionActionPayload {
  expected_version: number;
}

export interface PurchaseRequisitionRejectPayload {
  expected_version: number;
  rejection_reason: string;
}

export interface PurchaseRequisitionConvertPayload {
  expected_version: number;
  supplier_id: string;
  warehouse_id?: string | null;
  expected_delivery_date?: string | null;
  notes?: string | null;
}

export interface PurchaseRequisitionLineRead {
  id: string;
  requisition_id: string;
  product_id: string;
  suggested_supplier_id: string | null;
  suggested_supplier_name: string | null;
  line_number: number;
  sku: string;
  product_name: string;
  product_type: string;
  unit_of_measure: string;
  quantity: string;
  estimated_unit_cost: string;
  line_total: string;
  currency: string;
  notes: string | null;
}

export interface PurchaseRequisitionRead {
  id: string;
  pr_number: string;
  requester_membership_id: string;
  requester_name: string;
  warehouse_id: string | null;
  warehouse_code: string | null;
  warehouse_name: string | null;
  status: string;
  currency: string;
  needed_by_date: string | null;
  justification: string | null;
  estimated_total: string;
  submitted_at: string | null;
  approved_at: string | null;
  approved_by_membership_id: string | null;
  approver_name: string | null;
  rejected_at: string | null;
  rejected_by_membership_id: string | null;
  rejecter_name: string | null;
  rejection_reason: string | null;
  converted_at: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface PurchaseRequisitionDetailRead extends PurchaseRequisitionRead {
  lines: PurchaseRequisitionLineRead[];
}

export interface PurchaseRequisitionListParams {
  limit?: number;
  offset?: number;
  status?: string;
  warehouse_id?: string;
  requester_membership_id?: string;
  q?: string;
}

export interface PurchaseOrderLineInput {
  product_id: string;
  quantity: string | number;
  unit_cost: string | number;
  discount_pct?: string | number;
  over_receipt_tolerance_pct?: string | number | null;
}

export interface PurchaseOrderCreatePayload {
  supplier_id: string;
  warehouse_id: string;
  currency?: string | null;
  payment_terms_days?: number | null;
  expected_delivery_date?: string | null;
  notes?: string | null;
  lines: PurchaseOrderLineInput[];
}

export interface PurchaseOrderUpdatePayload {
  expected_version: number;
  supplier_id?: string | null;
  warehouse_id?: string | null;
  currency?: string | null;
  payment_terms_days?: number | null;
  expected_delivery_date?: string | null;
  notes?: string | null;
  lines?: PurchaseOrderLineInput[] | null;
}

export interface PurchaseOrderReasonActionPayload {
  expected_version: number;
  reason: string;
}

export interface PurchaseOrderLineRead {
  id: string;
  purchase_order_id: string;
  requisition_line_id: string | null;
  product_id: string;
  line_number: number;
  sku: string;
  product_name: string;
  product_type: string;
  unit_of_measure: string;
  quantity: string;
  received_qty: string;
  over_receipt_tolerance_pct: string;
  unit_cost: string;
  discount_pct: string;
  line_total: string;
  currency: string;
}

export interface PurchaseOrderRead {
  id: string;
  po_number: string;
  supplier_id: string;
  supplier_code: string;
  supplier_name: string;
  requisition_id: string | null;
  warehouse_id: string;
  warehouse_code: string;
  warehouse_name: string;
  creator_membership_id: string;
  creator_name: string;
  status: string;
  currency: string;
  payment_terms_days: number;
  expected_delivery_date: string | null;
  subtotal_amount: string;
  discount_total: string;
  grand_total: string;
  approved_at: string | null;
  approved_by_membership_id: string | null;
  approver_name: string | null;
  sent_at: string | null;
  closed_at: string | null;
  closed_reason: string | null;
  cancelled_at: string | null;
  cancellation_reason: string | null;
  notes: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface PurchaseOrderDetailRead extends PurchaseOrderRead {
  lines: PurchaseOrderLineRead[];
}

export interface PurchaseOrderListParams {
  limit?: number;
  offset?: number;
  status?: string;
  supplier_id?: string;
  warehouse_id?: string;
  q?: string;
}

export interface GoodsReceiptLineInput {
  po_line_id: string;
  quantity_received: string | number;
}

export interface GoodsReceiptCreatePayload {
  purchase_order_id: string;
  received_date: string;
  supplier_delivery_ref?: string | null;
  notes?: string | null;
  lines: GoodsReceiptLineInput[];
}

export interface GoodsReceiptUpdatePayload {
  expected_version: number;
  received_date?: string | null;
  supplier_delivery_ref?: string | null;
  notes?: string | null;
  lines?: GoodsReceiptLineInput[] | null;
}

export interface GoodsReceiptReversalLineInput {
  grn_line_id: string;
  quantity_returned: string | number;
  return_attribution?: "auto" | "unseeded" | "opening_seeded" | "already_billed";
}

export interface GoodsReceiptReversePayload {
  expected_version: number;
  reason: string;
  lines: GoodsReceiptReversalLineInput[];
}

export interface GoodsReceiptLineRead {
  id: string;
  goods_receipt_id: string;
  po_line_id: string;
  product_id: string;
  line_number: number;
  sku: string;
  product_name: string;
  unit_of_measure: string;
  quantity_received: string;
  returned_qty: string;
  unit_cost: string;
  currency: string;
  ledger_entry_id: string | null;
  ap_summary_status:
    | "available"
    | "not_posted"
    | "restricted"
    | "historical_mismatch"
    | "unavailable";
  ap_summary_message: string | null;
  grni_pool_kind: "post_cutover" | "opening_seeded" | "legacy_unposted" | null;
  grni_credit_amount: string | null;
  billed_qty: string | null;
  remaining_billable_qty: string | null;
  pending_credit_qty: string | null;
}

export interface GoodsReceiptReversalLineRead {
  id: string;
  reversal_id: string;
  grn_line_id: string;
  po_line_id: string;
  product_id: string;
  line_number: number;
  sku: string;
  product_name: string;
  quantity_returned: string;
  commercial_unit_cost: string;
  currency: string;
  valuation_unit_cost: string | null;
  valuation_currency: string | null;
  ledger_entry_id: string;
  ap_summary_status: "available" | "restricted" | "historical_missing_metadata";
  ap_summary_message: string | null;
  return_attribution:
    | "auto"
    | "unseeded"
    | "opening_seeded"
    | "already_billed"
    | null;
  grni_qty_reversed: string | null;
  legacy_qty_reversed: string | null;
  billed_qty_returned: string | null;
  grni_debit_amount: string | null;
  billed_grni_debit_amount: string | null;
  legacy_adj_debit_amount: string | null;
  settled_credit_qty: string | null;
  pending_credit_qty: string | null;
}

export interface GoodsReceiptReversalRead {
  id: string;
  reversal_number: string;
  goods_receipt_id: string;
  grn_number: string;
  purchase_order_id: string;
  po_number: string;
  warehouse_id: string;
  warehouse_code: string;
  actor_membership_id: string;
  actor_name: string;
  reason: string;
  posted_at: string;
  created_at: string;
  lines: GoodsReceiptReversalLineRead[];
}

export interface GoodsReceiptRead {
  id: string;
  grn_number: string;
  purchase_order_id: string;
  po_number: string;
  supplier_id: string;
  supplier_code: string;
  supplier_name: string;
  warehouse_id: string;
  warehouse_code: string;
  warehouse_name: string;
  receiver_membership_id: string;
  receiver_name: string;
  status: string;
  supplier_delivery_ref: string | null;
  received_date: string;
  posted_at: string | null;
  posted_by_membership_id: string | null;
  poster_name: string | null;
  notes: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface GoodsReceiptDetailRead extends GoodsReceiptRead {
  lines: GoodsReceiptLineRead[];
  reversals: GoodsReceiptReversalRead[];
}

export interface GoodsReceiptListParams {
  limit?: number;
  offset?: number;
  status?: string;
  purchase_order_id?: string;
  supplier_id?: string;
  warehouse_id?: string;
  q?: string;
}
