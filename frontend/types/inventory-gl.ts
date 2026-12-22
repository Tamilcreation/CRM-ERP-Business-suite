export interface OpeningGrnLineInput {
  grn_line_id: string;
  quantity: string;
  unit_cost: string;
}
export interface InventoryGlActivateRequest {
  cutover_date: string;
  opening_grn_lines: OpeningGrnLineInput[];
  notes?: string | null;
}
export interface AccountBalanceDeltaRead {
  account_id: string;
  account_code: string;
  account_name: string;
  current_gl_balance: string;
  target_value: string;
  delta_amount: string;
}
export interface PreCutoverGrnLineRead {
  grn_id: string;
  grn_number: string;
  grn_line_id: string;
  po_number: string;
  sku: string;
  net_received_qty: string;
  unit_cost: string;
  currency: string;
  line_value: string;
}
export interface CutoverBlockerRead {
  code: string;
  message: string;
  details: Record<string, unknown> | null;
}
export interface IncompleteBalanceItemRead {
  warehouse_id: string;
  product_id: string;
  on_hand_qty: string;
  wac_status: string;
}
export interface InventoryGlCutoverPreviewRead {
  inventory_gl_enabled: boolean;
  inventory_gl_cutover_date: string | null;
  inventory_gl_cutover_at: string | null;
  org_timezone: string;
  expected_cutover_date: string;
  functional_currency: string | null;
  can_activate: boolean;
  blockers: CutoverBlockerRead[];
  accounts: Record<string, AccountBalanceDeltaRead>;
  opening_balance_equity_delta: string;
  positive_balance_count: number;
  in_transit_line_count: number;
  future_dated_journal_count: number;
  future_dated_journal_ids: string[];
  pre_cutover_grn_lines: PreCutoverGrnLineRead[];
}
export interface InventoryGlActivateResultRead {
  inventory_gl_enabled: boolean;
  cutover_date: string;
  cutover_at: string;
  functional_currency: string;
  journal_entry_id: string | null;
  journal_entry_number: string | null;
  opening_snapshot_count: number;
  in_transit_snapshot_count: number;
  opening_grn_seeded_count: number;
  legacy_unposted_grn_count: number;
  accounts: Record<string, AccountBalanceDeltaRead>;
  opening_balance_equity_delta: string;
}
export interface InventoryControlReconciliationRead {
  as_of_date: string;
  cutover_date: string;
  currency: string;
  inventory_account_id: string;
  inventory_account_code: string;
  in_transit_account_id: string;
  in_transit_account_code: string;
  opening_on_hand_value: string;
  post_cutover_on_hand_delta: string;
  subledger_on_hand_value: string;
  gl_on_hand_balance: string;
  gl_on_hand_system_posted: string;
  gl_on_hand_manual_or_other: string;
  variance_on_hand: string;
  opening_in_transit_value: string;
  post_cutover_in_transit_delta: string;
  subledger_in_transit_value: string;
  gl_in_transit_balance: string;
  gl_in_transit_system_posted: string;
  gl_in_transit_manual_or_other: string;
  variance_in_transit: string;
  is_reconciled: boolean;
  valuation_complete: boolean;
  incomplete_balances: IncompleteBalanceItemRead[];
}
