export type AccountType =
  | "asset"
  | "liability"
  | "equity"
  | "revenue"
  | "expense";

export type NormalBalance = "debit" | "credit";

export type FiscalYearStatus = "open" | "closed";

export type FiscalPeriodStatus = "open" | "soft_closed" | "hard_closed";

export type JournalEntryStatus = "draft" | "posted" | "reversed";

export type PartnerType = "crm_account" | "supplier";

export type JournalEntryKind = "manual" | "opening_balance";

export interface FinanceSettingsRead {
  gl_functional_currency: string | null;
  gl_initialized_at: string | null;
  gl_posting_enabled: boolean;
  allow_self_posting_journal: boolean;
  fiscal_year_start_month: number;
  accounting_basis: string;
  has_fiscal_years: boolean;
  has_posted_journals: boolean;
}

export interface FinanceInitializePayload {
  functional_currency: string;
  fiscal_year_start_month?: number;
  initial_fiscal_year_start_year: number;
  seed_coa_template?: boolean;
}

export interface FinanceInitializeResponse {
  settings: FinanceSettingsRead;
  accounts_created: number;
  fiscal_year_id: string;
  fiscal_year_code: string;
  periods_created: number;
}

export interface AccountListParams {
  account_type?: AccountType;
  is_active?: boolean;
  is_group?: boolean;
  currency?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface AccountCreatePayload {
  code: string;
  name: string;
  account_type: AccountType;
  parent_account_id?: string | null;
  account_subtype?: string | null;
  is_contra?: boolean;
  is_group?: boolean;
  currency?: string | null;
  description?: string | null;
  is_active?: boolean;
}

export interface AccountUpdatePayload {
  expected_version: number;
  name?: string | null;
  parent_account_id?: string | null;
  account_type?: AccountType | null;
  account_subtype?: string | null;
  is_contra?: boolean | null;
  is_group?: boolean | null;
  currency?: string | null;
  description?: string | null;
  is_active?: boolean | null;
}

export interface AccountRead {
  id: string;
  code: string;
  name: string;
  account_type: AccountType;
  account_subtype: string | null;
  normal_balance: NormalBalance;
  is_contra: boolean;
  is_group: boolean;
  is_system: boolean;
  parent_account_id: string | null;
  parent_account_code: string | null;
  parent_account_name: string | null;
  currency: string | null;
  description: string | null;
  is_active: boolean;
  has_postings: boolean;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface FiscalYearCreatePayload {
  start_year: number;
  code?: string | null;
  name?: string | null;
}

export interface FiscalPeriodRead {
  id: string;
  fiscal_year_id: string;
  fiscal_year_code: string | null;
  period_number: number;
  code: string;
  name: string;
  start_date: string;
  end_date: string;
  status: FiscalPeriodStatus;
  closed_at: string | null;
  closed_by_membership_id: string | null;
  reopened_at: string | null;
  reopen_reason: string | null;
  version: number;
  updated_at: string;
}

export interface FiscalYearRead {
  id: string;
  code: string;
  name: string;
  start_date: string;
  end_date: string;
  status: FiscalYearStatus;
  version: number;
  periods: FiscalPeriodRead[];
  created_at: string;
  updated_at: string;
}

export interface VersionActionPayload {
  expected_version: number;
}

export interface PeriodReopenPayload {
  expected_version: number;
  reason: string;
}

export interface JournalLineInputPayload {
  account_id: string;
  debit_amount?: string | number;
  credit_amount?: string | number;
  branch_id?: string | null;
  memo?: string | null;
  partner_type?: PartnerType | null;
  partner_id?: string | null;
}

export interface JournalEntryCreatePayload {
  posting_date: string;
  description: string;
  entry_kind?: JournalEntryKind;
  reference?: string | null;
  notes?: string | null;
  lines: JournalLineInputPayload[];
}

export interface JournalEntryUpdatePayload {
  expected_version: number;
  posting_date?: string | null;
  description?: string | null;
  reference?: string | null;
  notes?: string | null;
  lines?: JournalLineInputPayload[] | null;
}

export interface JournalPostPayload {
  expected_version: number;
  closed_period_override_reason?: string | null;
}

export interface JournalReversePayload {
  expected_version: number;
  reversal_date: string;
  reason: string;
  closed_period_override_reason?: string | null;
}

export interface JournalListParams {
  status?: JournalEntryStatus;
  fiscal_period_id?: string;
  source_module?: string;
  from_date?: string;
  to_date?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface JournalLineRead {
  id: string;
  line_number: number;
  account_id: string;
  account_code: string;
  account_name: string;
  account_type: AccountType;
  branch_id: string | null;
  currency: string;
  debit_amount: string;
  credit_amount: string;
  memo: string | null;
  partner_type: PartnerType | null;
  partner_id: string | null;
}

export interface JournalEntryRead {
  id: string;
  entry_number: string;
  fiscal_period_id: string;
  fiscal_period_code: string | null;
  posting_date: string;
  status: JournalEntryStatus;
  currency: string;
  total_debit: string;
  total_credit: string;
  is_balanced: boolean;
  line_count: number;
  description: string;
  reference: string | null;
  source_module: string;
  source_type: string | null;
  source_id: string | null;
  source_event: string | null;
  creator_membership_id: string;
  posted_at: string | null;
  posted_by_membership_id: string | null;
  reverses_entry_id: string | null;
  reversed_by_entry_id: string | null;
  closed_period_override_reason: string | null;
  notes: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface JournalEntryDetailRead extends JournalEntryRead {
  lines: JournalLineRead[];
}

export interface TrialBalanceParams {
  to_date: string;
  from_date?: string;
}

export interface TrialBalanceRow {
  account_id: string;
  account_code: string;
  account_name: string;
  account_type: AccountType;
  normal_balance: NormalBalance;
  is_contra: boolean;
  opening_debit: string;
  opening_credit: string;
  period_debit: string;
  period_credit: string;
  closing_debit: string;
  closing_credit: string;
}

export interface TrialBalanceReport {
  currency: string;
  from_date: string | null;
  to_date: string;
  rows: TrialBalanceRow[];
  total_opening_debit: string;
  total_opening_credit: string;
  total_period_debit: string;
  total_period_credit: string;
  total_closing_debit: string;
  total_closing_credit: string;
  is_balanced: boolean;
}

export interface GeneralLedgerParams {
  account_id: string;
  from_date: string;
  to_date: string;
  limit?: number;
  offset?: number;
}

export interface GeneralLedgerLineRow {
  entry_id: string;
  entry_number: string;
  posting_date: string;
  status: JournalEntryStatus;
  source_module: string;
  description: string;
  reference: string | null;
  memo: string | null;
  debit_amount: string;
  credit_amount: string;
  running_balance: string;
}

export interface GeneralLedgerReport {
  account_id: string;
  account_code: string;
  account_name: string;
  account_type: AccountType;
  normal_balance: NormalBalance;
  currency: string;
  from_date: string;
  to_date: string;
  opening_balance: string;
  closing_balance: string;
  period_debit: string;
  period_credit: string;
  rows: GeneralLedgerLineRow[];
  total_rows: number;
  limit: number;
  offset: number;
}

export interface FinancialStatementRow {
  account_id: string;
  account_code: string;
  account_name: string;
  account_type: AccountType;
  account_subtype: string | null;
  is_contra: boolean;
  amount: string;
}

export interface ProfitAndLossParams {
  from_date: string;
  to_date: string;
}

export interface ProfitAndLossReport {
  currency: string;
  from_date: string;
  to_date: string;
  revenue_rows: FinancialStatementRow[];
  expense_rows: FinancialStatementRow[];
  total_revenue: string;
  total_expenses: string;
  net_income: string;
}

export interface BalanceSheetReport {
  currency: string;
  as_of_date: string;
  current_fiscal_year_start: string | null;
  asset_rows: FinancialStatementRow[];
  liability_rows: FinancialStatementRow[];
  equity_rows: FinancialStatementRow[];
  total_assets: string;
  total_liabilities: string;
  posted_equity: string;
  prior_years_unclosed_earnings: string;
  current_year_net_income: string;
  total_equity: string;
  total_liabilities_and_equity: string;
  is_balanced: boolean;
}
