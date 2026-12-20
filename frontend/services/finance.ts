import { apiRequest } from "@/services/api-client";
import { buildQueryString, idempotencyHeaders } from "@/services/sales";
import type { PaginatedResponse } from "@/types/api";
import type {
  AccountCreatePayload,
  AccountListParams,
  AccountRead,
  AccountUpdatePayload,
  BalanceSheetReport,
  FinanceInitializePayload,
  FinanceInitializeResponse,
  FinanceSettingsRead,
  FiscalPeriodRead,
  FiscalPeriodStatus,
  FiscalYearCreatePayload,
  FiscalYearRead,
  GeneralLedgerParams,
  GeneralLedgerReport,
  JournalEntryCreatePayload,
  JournalEntryDetailRead,
  JournalEntryRead,
  JournalEntryUpdatePayload,
  JournalListParams,
  JournalPostPayload,
  JournalReversePayload,
  PeriodReopenPayload,
  ProfitAndLossParams,
  ProfitAndLossReport,
  TrialBalanceParams,
  TrialBalanceReport,
  VersionActionPayload,
} from "@/types/finance";

// --- Settings & Initialization ---

export function getFinanceSettings(
  signal?: AbortSignal
): Promise<FinanceSettingsRead> {
  return apiRequest<FinanceSettingsRead>("/finance/settings", { signal });
}

export function initializeFinance(
  payload: FinanceInitializePayload,
  idempotencyKey?: string
): Promise<FinanceInitializeResponse> {
  return apiRequest<FinanceInitializeResponse>("/finance/initialize", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

// --- Chart of Accounts ---

export function listAccounts(
  params: AccountListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<AccountRead>> {
  const qs = buildQueryString(params);
  return apiRequest<PaginatedResponse<AccountRead>>(`/finance/accounts${qs}`, {
    signal,
  });
}

export function createAccount(
  payload: AccountCreatePayload,
  idempotencyKey?: string
): Promise<AccountRead> {
  return apiRequest<AccountRead>("/finance/accounts", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function getAccount(
  accountId: string,
  signal?: AbortSignal
): Promise<AccountRead> {
  return apiRequest<AccountRead>(`/finance/accounts/${accountId}`, { signal });
}

export function updateAccount(
  accountId: string,
  payload: AccountUpdatePayload
): Promise<AccountRead> {
  return apiRequest<AccountRead>(`/finance/accounts/${accountId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteAccount(
  accountId: string,
  expectedVersion: number
): Promise<void> {
  const qs = buildQueryString({ expected_version: expectedVersion });
  return apiRequest<void>(`/finance/accounts/${accountId}${qs}`, {
    method: "DELETE",
  });
}

// --- Fiscal Years & Periods ---

export function listFiscalYears(
  includePeriods = true,
  signal?: AbortSignal
): Promise<FiscalYearRead[]> {
  const qs = buildQueryString({ include_periods: includePeriods });
  return apiRequest<FiscalYearRead[]>(`/finance/fiscal-years${qs}`, { signal });
}

export function createFiscalYear(
  payload: FiscalYearCreatePayload,
  idempotencyKey?: string
): Promise<FiscalYearRead> {
  return apiRequest<FiscalYearRead>("/finance/fiscal-years", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function closeFiscalYear(
  fyId: string,
  payload: VersionActionPayload,
  idempotencyKey?: string
): Promise<FiscalYearRead> {
  return apiRequest<FiscalYearRead>(`/finance/fiscal-years/${fyId}/close`, {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function listPeriods(
  params: { fiscal_year_id?: string; status?: FiscalPeriodStatus } = {},
  signal?: AbortSignal
): Promise<FiscalPeriodRead[]> {
  const qs = buildQueryString(params);
  return apiRequest<FiscalPeriodRead[]>(`/finance/periods${qs}`, { signal });
}

export function softClosePeriod(
  periodId: string,
  payload: VersionActionPayload,
  idempotencyKey?: string
): Promise<FiscalPeriodRead> {
  return apiRequest<FiscalPeriodRead>(`/finance/periods/${periodId}/soft-close`, {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function hardClosePeriod(
  periodId: string,
  payload: VersionActionPayload,
  idempotencyKey?: string
): Promise<FiscalPeriodRead> {
  return apiRequest<FiscalPeriodRead>(`/finance/periods/${periodId}/hard-close`, {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function reopenPeriod(
  periodId: string,
  payload: PeriodReopenPayload,
  idempotencyKey?: string
): Promise<FiscalPeriodRead> {
  return apiRequest<FiscalPeriodRead>(`/finance/periods/${periodId}/reopen`, {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

// --- Journal Entries ---

export function listJournals(
  params: JournalListParams = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<JournalEntryRead>> {
  const qs = buildQueryString(params);
  return apiRequest<PaginatedResponse<JournalEntryRead>>(
    `/finance/journals${qs}`,
    { signal }
  );
}

export function exportJournalsCsv(
  params: Pick<JournalListParams, "status" | "from_date" | "to_date"> = {}
): Promise<string> {
  const qs = buildQueryString(params);
  return apiRequest<string>(`/finance/journals/export${qs}`);
}

export function createJournal(
  payload: JournalEntryCreatePayload,
  idempotencyKey?: string
): Promise<JournalEntryDetailRead> {
  return apiRequest<JournalEntryDetailRead>("/finance/journals", {
    method: "POST",
    body: payload,
    headers: idempotencyHeaders(idempotencyKey),
  });
}

export function getJournal(
  entryId: string,
  signal?: AbortSignal
): Promise<JournalEntryDetailRead> {
  return apiRequest<JournalEntryDetailRead>(`/finance/journals/${entryId}`, {
    signal,
  });
}

export function updateJournal(
  entryId: string,
  payload: JournalEntryUpdatePayload
): Promise<JournalEntryDetailRead> {
  return apiRequest<JournalEntryDetailRead>(`/finance/journals/${entryId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function deleteJournal(
  entryId: string,
  expectedVersion: number
): Promise<void> {
  const qs = buildQueryString({ expected_version: expectedVersion });
  return apiRequest<void>(`/finance/journals/${entryId}${qs}`, {
    method: "DELETE",
  });
}

export function postJournal(
  entryId: string,
  payload: JournalPostPayload,
  idempotencyKey?: string
): Promise<JournalEntryDetailRead> {
  return apiRequest<JournalEntryDetailRead>(
    `/finance/journals/${entryId}/post`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

export function reverseJournal(
  entryId: string,
  payload: JournalReversePayload,
  idempotencyKey?: string
): Promise<JournalEntryDetailRead> {
  return apiRequest<JournalEntryDetailRead>(
    `/finance/journals/${entryId}/reverse`,
    {
      method: "POST",
      body: payload,
      headers: idempotencyHeaders(idempotencyKey),
    }
  );
}

// --- Financial Reports ---

export function getTrialBalance(
  params: TrialBalanceParams,
  signal?: AbortSignal
): Promise<TrialBalanceReport> {
  const qs = buildQueryString(params);
  return apiRequest<TrialBalanceReport>(
    `/finance/reports/trial-balance${qs}`,
    { signal }
  );
}

export function exportTrialBalanceCsv(
  params: TrialBalanceParams
): Promise<string> {
  const qs = buildQueryString(params);
  return apiRequest<string>(`/finance/reports/trial-balance/export${qs}`);
}

export function getGeneralLedger(
  params: GeneralLedgerParams,
  signal?: AbortSignal
): Promise<GeneralLedgerReport> {
  const qs = buildQueryString(params);
  return apiRequest<GeneralLedgerReport>(
    `/finance/reports/general-ledger${qs}`,
    { signal }
  );
}

export function getProfitAndLoss(
  params: ProfitAndLossParams,
  signal?: AbortSignal
): Promise<ProfitAndLossReport> {
  const qs = buildQueryString(params);
  return apiRequest<ProfitAndLossReport>(
    `/finance/reports/profit-and-loss${qs}`,
    { signal }
  );
}

export function getBalanceSheet(
  asOfDate: string,
  signal?: AbortSignal
): Promise<BalanceSheetReport> {
  const qs = buildQueryString({ as_of_date: asOfDate });
  return apiRequest<BalanceSheetReport>(
    `/finance/reports/balance-sheet${qs}`,
    { signal }
  );
}
