export type ProductType = "good" | "service";

export type PriceResolutionSource =
  | "explicit_book"
  | "customer_book"
  | "default_book"
  | "product_default";

export type QuotationStatus =
  | "draft"
  | "sent"
  | "accepted"
  | "rejected"
  | "expired"
  | "cancelled";

export type QuotationVersionStatus =
  | "draft"
  | "issued"
  | "accepted"
  | "superseded";

export type SalesOrderStatus = "draft" | "confirmed" | "cancelled";

export type InvoicingStatus =
  | "not_ready"
  | "ready_for_invoicing"
  | "handed_off"
  | "invoiced";

export type FulfillmentStatus =
  | "pending"
  | "ready_for_reservation"
  | "cancelled";

export type SalesOwnershipEntityType = "quotation" | "order";

export const SALES_LIMITS = {
  MAX_LINES_PER_DOCUMENT: 200,
  MIN_QUANTITY_EXCLUSIVE: 0,
  MAX_QUANTITY: 1_000_000,
  MIN_UNIT_PRICE: 0,
  MAX_UNIT_PRICE: 9_999_999.9999,
  MIN_DISCOUNT_PCT: 0,
  MAX_DISCOUNT_PCT: 100,
  MAX_TEXT_LENGTH: 10_000,
  MAX_LINE_DESCRIPTION_LENGTH: 500,
  MAX_REASSIGN_ENTITIES: 100,
} as const;

// --- Pricing ---

export interface PriceResolveParams {
  product_id: string;
  currency: string;
  quantity?: string;
  account_id?: string | null;
  price_book_id?: string | null;
}

export interface PriceResolveRead {
  product_id: string;
  sku: string;
  name: string;
  description: string | null;
  unit_of_measure: string;
  product_type: ProductType | string;
  price_book_id: string | null;
  price_book_entry_id: string | null;
  source: PriceResolutionSource;
  currency: string;
  unit_price: string;
  max_discount_pct: string | null;
}

// --- Products ---

export interface SalesProduct {
  id: string;
  sku: string;
  name: string;
  description: string | null;
  product_type: ProductType | string;
  unit_of_measure: string;
  default_unit_price: string;
  currency: string;
  is_active: boolean;
  hsn_sac_code?: string | null;
  default_tax_rate_id?: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProductListParams {
  q?: string;
  is_active?: boolean;
  product_type?: ProductType;
  currency?: string;
  limit?: number;
  offset?: number;
}

export interface ProductCreatePayload {
  sku: string;
  name: string;
  description?: string | null;
  product_type?: ProductType;
  unit_of_measure?: string;
  default_unit_price?: string;
  currency: string;
  is_active?: boolean;
  hsn_sac_code?: string | null;
  default_tax_rate_id?: string | null;
}

export interface ProductUpdatePayload {
  sku?: string;
  name?: string;
  description?: string | null;
  product_type?: ProductType;
  unit_of_measure?: string;
  default_unit_price?: string;
  currency?: string;
  is_active?: boolean;
  hsn_sac_code?: string | null;
  default_tax_rate_id?: string | null;
}

// --- Price Books & Entries ---

export interface PriceBookEntry {
  id: string;
  price_book_id: string;
  product_id: string;
  product_sku: string | null;
  product_name: string | null;
  min_quantity: string;
  unit_price: string;
  max_discount_pct: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface PriceBook {
  id: string;
  name: string;
  code: string;
  account_id: string | null;
  currency: string;
  is_default: boolean;
  is_active: boolean;
  valid_from: string | null;
  valid_to: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface PriceBookDetail extends PriceBook {
  entries: PriceBookEntry[];
}

export interface PriceBookListParams {
  q?: string;
  is_active?: boolean;
  is_default?: boolean;
  currency?: string;
  account_id?: string;
  limit?: number;
  offset?: number;
}

export interface PriceBookCreatePayload {
  name: string;
  code: string;
  account_id?: string | null;
  currency: string;
  is_default?: boolean;
  is_active?: boolean;
  valid_from?: string | null;
  valid_to?: string | null;
}

export interface PriceBookUpdatePayload {
  expected_version: number;
  name?: string;
  code?: string;
  is_default?: boolean;
  is_active?: boolean;
  valid_from?: string | null;
  valid_to?: string | null;
}

export interface PriceBookEntryCreatePayload {
  product_id: string;
  min_quantity?: string;
  unit_price: string;
  max_discount_pct?: string | null;
  is_active?: boolean;
}

export interface PriceBookEntryUpdatePayload {
  min_quantity?: string;
  unit_price?: string;
  max_discount_pct?: string | null;
  is_active?: boolean;
}

// --- Deal Line Items ---

export interface DealLine {
  id: string;
  deal_id: string;
  product_id: string;
  product_sku: string | null;
  product_name: string | null;
  price_book_entry_id: string | null;
  line_number: number;
  description: string | null;
  quantity: string;
  unit_price: string;
  discount_pct: string;
  line_total: string;
  currency: string;
  created_at: string;
  updated_at: string;
}

export interface DealLinesCollection {
  deal_id: string;
  deal_version: number;
  currency: string;
  deal_amount: string;
  items: DealLine[];
}

export interface DealLineMutationResult {
  line: DealLine;
  deal_id: string;
  deal_version: number;
  currency: string;
  deal_amount: string;
}

export interface DealLineCreatePayload {
  deal_expected_version: number;
  product_id: string;
  price_book_id?: string | null;
  description?: string | null;
  quantity?: string;
  unit_price?: string | null;
  discount_pct?: string;
  currency?: string | null;
}

export interface DealLineUpdatePayload {
  deal_expected_version: number;
  product_id?: string;
  price_book_id?: string | null;
  description?: string | null;
  quantity?: string;
  unit_price?: string | null;
  discount_pct?: string;
}

// --- Quotations ---

export interface QuotationLineInput {
  product_id: string;
  description?: string | null;
  quantity?: string;
  unit_price?: string | null;
  discount_pct?: string;
  price_book_id?: string | null;
}

export interface QuotationLineUpdatePayload {
  expected_version: number;
  product_id?: string;
  description?: string | null;
  quantity?: string;
  unit_price?: string | null;
  discount_pct?: string;
  price_book_id?: string | null;
}

export interface QuotationLine {
  id: string;
  quotation_version_id: string;
  product_id: string | null;
  price_book_entry_id: string | null;
  line_number: number;
  sku_snapshot: string | null;
  name_snapshot: string;
  description_snapshot: string | null;
  unit_of_measure: string;
  quantity: string;
  unit_price: string;
  discount_pct: string;
  line_total: string;
  currency: string;
}

export interface QuotationVersionSummary {
  id: string;
  version_number: number;
  status: QuotationVersionStatus | string;
  currency: string;
  subtotal_amount: string;
  discount_total: string;
  grand_total: string;
  terms_text: string | null;
  issued_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface Quotation {
  id: string;
  quote_number: string;
  deal_id: string | null;
  account_id: string;
  contact_id: string | null;
  owner_membership_id: string | null;
  price_book_id: string | null;
  status: QuotationStatus | string;
  current_version_number: number;
  currency: string;
  valid_until: string | null;
  subtotal_amount: string;
  discount_total: string;
  grand_total: string;
  sent_at: string | null;
  accepted_at: string | null;
  rejected_at: string | null;
  rejection_reason: string | null;
  notes: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface QuotationDetail extends Quotation {
  versions: QuotationVersionSummary[];
  lines: QuotationLine[];
}

export interface QuotationListParams {
  status?: QuotationStatus;
  account_id?: string;
  deal_id?: string;
  owner_membership_id?: string;
  unassigned?: boolean;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface QuotationCreatePayload {
  account_id: string;
  deal_id?: string | null;
  contact_id?: string | null;
  owner_membership_id?: string | null;
  price_book_id?: string | null;
  currency?: string | null;
  valid_until?: string | null;
  notes?: string | null;
  terms_text?: string | null;
  copy_deal_lines?: boolean;
  lines?: QuotationLineInput[] | null;
}

export interface QuotationUpdatePayload {
  expected_version: number;
  account_id?: string;
  deal_id?: string | null;
  contact_id?: string | null;
  price_book_id?: string | null;
  currency?: string;
  valid_until?: string | null;
  notes?: string | null;
  terms_text?: string | null;
}

export interface QuotationVersionActionPayload {
  expected_version: number;
}

export interface QuotationRejectPayload {
  expected_version: number;
  rejection_reason: string;
}

export interface QuotationRevisePayload {
  expected_version: number;
  valid_until?: string | null;
  terms_text?: string | null;
}

export interface QuotationConvertToOrderPayload {
  expected_version: number;
  owner_membership_id?: string | null;
  notes?: string | null;
}

// --- Sales Orders & Phase 3 Handoff ---

export interface SalesOrderLineInput {
  product_id: string;
  description?: string | null;
  quantity?: string;
  unit_price?: string | null;
  discount_pct?: string;
  price_book_id?: string | null;
}

export interface SalesOrderLineUpdatePayload {
  expected_version: number;
  product_id?: string;
  description?: string | null;
  quantity?: string;
  unit_price?: string | null;
  discount_pct?: string;
  price_book_id?: string | null;
}

export interface SalesOrderLine {
  id: string;
  order_id: string;
  quotation_line_id: string | null;
  product_id: string | null;
  price_book_entry_id: string | null;
  line_number: number;
  sku_snapshot: string | null;
  name_snapshot: string;
  description_snapshot: string | null;
  unit_of_measure: string;
  quantity: string;
  unit_price: string;
  discount_pct: string;
  line_total: string;
  currency: string;
}

export interface SalesOrder {
  id: string;
  order_number: string;
  quotation_id: string | null;
  quotation_version_id: string | null;
  deal_id: string | null;
  account_id: string;
  contact_id: string | null;
  owner_membership_id: string | null;
  status: SalesOrderStatus | string;
  invoicing_status: InvoicingStatus | string;
  fulfillment_status: FulfillmentStatus | string;
  currency: string;
  subtotal_amount: string;
  discount_total: string;
  grand_total: string;
  confirmed_at: string | null;
  confirmed_by_membership_id: string | null;
  invoicing_handoff_at: string | null;
  external_invoice_ref: string | null;
  notes: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface SalesOrderDetail extends SalesOrder {
  lines: SalesOrderLine[];
}

export interface SalesOrderInvoiceHandoff {
  order_id: string;
  order_number: string;
  account_id: string;
  deal_id: string | null;
  contact_id: string | null;
  currency: string;
  subtotal_amount: string;
  discount_total: string;
  grand_total: string;
  status: SalesOrderStatus | string;
  invoicing_status: InvoicingStatus | string;
  invoicing_handoff_at: string;
  version: number;
  lines: SalesOrderLine[];
}

export interface SalesOrderListParams {
  status?: SalesOrderStatus;
  invoicing_status?: InvoicingStatus;
  fulfillment_status?: FulfillmentStatus;
  account_id?: string;
  deal_id?: string;
  quotation_id?: string;
  owner_membership_id?: string;
  unassigned?: boolean;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface SalesOrderCreatePayload {
  account_id: string;
  deal_id?: string | null;
  contact_id?: string | null;
  owner_membership_id?: string | null;
  price_book_id?: string | null;
  currency?: string | null;
  notes?: string | null;
  lines?: SalesOrderLineInput[];
}

export interface SalesOrderUpdatePayload {
  expected_version: number;
  account_id?: string;
  deal_id?: string | null;
  contact_id?: string | null;
  currency?: string;
  notes?: string | null;
}

export interface SalesOrderActionPayload {
  expected_version: number;
}

export interface SalesOrderConfirmPayload {
  expected_version: number;
  warehouse_id?: string | null;
}

// --- Bulk Ownership Reassignment ---

export interface SalesOwnershipReassignPayload {
  entity_type: SalesOwnershipEntityType;
  entity_ids: string[];
  target_owner_membership_id: string;
}

export interface SalesOwnershipReassignResponse {
  entity_type: SalesOwnershipEntityType;
  updated_count: number;
  target_owner_membership_id: string;
}
