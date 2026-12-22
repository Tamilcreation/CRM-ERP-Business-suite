export type StockMovementType =
  | "opening_balance"
  | "adjustment_in"
  | "adjustment_out"
  | "transfer_out"
  | "transfer_in"
  | "transfer_cancel_in"
  | "reservation_hold"
  | "reservation_release"
  | "fulfillment_out";

export type StockAdjustmentMovementType =
  | "opening_balance"
  | "adjustment_in"
  | "adjustment_out";

export type StockTransferStatus =
  | "draft"
  | "in_transit"
  | "received"
  | "cancelled";

export type StockReservationStatus =
  | "active"
  | "released"
  | "fulfilled"
  | "cancelled";

export interface Warehouse {
  id: string;
  code: string;
  name: string;
  branch_id: string | null;
  address: Record<string, unknown> | null;
  is_default: boolean;
  is_active: boolean;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface WarehouseListParams {
  limit?: number;
  offset?: number;
  is_active?: boolean;
  branch_id?: string;
  q?: string;
}

export interface WarehouseCreatePayload {
  code: string;
  name: string;
  branch_id?: string | null;
  address?: Record<string, unknown> | null;
  is_default?: boolean;
  is_active?: boolean;
}

export interface WarehouseUpdatePayload {
  expected_version: number;
  code?: string;
  name?: string;
  branch_id?: string | null;
  address?: Record<string, unknown> | null;
  is_default?: boolean;
  is_active?: boolean;
}

export interface StockBalance {
  id: string;
  warehouse_id: string;
  warehouse_code: string;
  warehouse_name: string;
  product_id: string;
  sku: string;
  product_name: string;
  unit_of_measure: string;
  on_hand_qty: string;
  reserved_qty: string;
  available_qty: string;
  reorder_point: string | null;
  is_low_stock: boolean;
  last_movement_at: string | null;
  version: number;
  updated_at: string;
}

export interface StockBalanceListParams {
  limit?: number;
  offset?: number;
  warehouse_id?: string;
  product_id?: string;
  low_stock_only?: boolean;
  q?: string;
}

export interface StockReorderPointUpdatePayload {
  expected_version: number;
  reorder_point: string | null;
}

export interface StockLedgerEntry {
  id: string;
  warehouse_id: string;
  warehouse_code: string;
  product_id: string;
  sku: string;
  product_name: string;
  movement_type: StockMovementType | string;
  quantity_delta: string;
  balance_after: string;
  unit_cost: string | null;
  currency: string | null;
  reference_type: string | null;
  reference_id: string | null;
  reference_number: string | null;
  reason: string | null;
  actor_membership_id: string | null;
  occurred_at: string;
  created_at: string;
}

export interface StockLedgerListParams {
  limit?: number;
  offset?: number;
  warehouse_id?: string;
  product_id?: string;
  movement_type?: StockMovementType | string;
  from_dt?: string;
  to_dt?: string;
}

export interface StockAdjustmentCreatePayload {
  warehouse_id: string;
  product_id: string;
  movement_type: StockAdjustmentMovementType;
  quantity: string;
  unit_cost?: string | null;
  currency?: string | null;
  reason: string;
}

export interface StockAdjustmentResult {
  balance: StockBalance;
  ledger_entry: StockLedgerEntry;
}

export interface StockTransferLineInput {
  product_id: string;
  quantity: string;
}

export interface StockTransferLine {
  id: string;
  transfer_id: string;
  product_id: string;
  sku: string;
  product_name: string;
  unit_of_measure: string;
  line_number: number;
  quantity: string;
}

export interface StockTransfer {
  id: string;
  transfer_number: string;
  source_warehouse_id: string;
  source_warehouse_code: string;
  source_warehouse_name?: string | null;
  destination_warehouse_id: string;
  destination_warehouse_code: string;
  destination_warehouse_name?: string | null;
  status: StockTransferStatus | string;
  notes: string | null;
  dispatched_at: string | null;
  dispatched_by_membership_id?: string | null;
  received_at: string | null;
  received_by_membership_id?: string | null;
  cancelled_at?: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface StockTransferDetail extends StockTransfer {
  lines: StockTransferLine[];
}

export interface StockTransferListParams {
  limit?: number;
  offset?: number;
  status?: StockTransferStatus | string;
  source_warehouse_id?: string;
  destination_warehouse_id?: string;
  q?: string;
}

export interface StockTransferCreatePayload {
  source_warehouse_id: string;
  destination_warehouse_id: string;
  notes?: string | null;
  lines: StockTransferLineInput[];
}

export interface StockTransferUpdatePayload {
  expected_version: number;
  source_warehouse_id?: string;
  destination_warehouse_id?: string;
  notes?: string | null;
  lines?: StockTransferLineInput[];
}

export interface StockTransferActionPayload {
  expected_version: number;
}

export interface StockReservation {
  id: string;
  warehouse_id: string;
  warehouse_code: string;
  product_id: string;
  sku: string;
  product_name: string;
  order_id: string;
  order_number: string | null;
  order_line_id: string;
  reserved_qty: string;
  status: StockReservationStatus | string;
  released_reason: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface StockReservationListParams {
  limit?: number;
  offset?: number;
  order_id?: string;
  warehouse_id?: string;
  product_id?: string;
  status?: StockReservationStatus | string;
}

export interface StockReservationReleasePayload {
  expected_version: number;
  reason: string;
}

export interface InventoryShortageItem {
  product_id: string;
  sku: string;
  warehouse_code: string;
  required_qty: string;
  available_qty: string;
  shortfall_qty: string;
}
