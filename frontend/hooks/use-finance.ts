"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useActiveTenantId } from "@/hooks/use-crm";
import {
  closeFiscalYear,
  createAccount,
  createFiscalYear,
  createJournal,
  deleteAccount,
  deleteJournal,
  getBalanceSheet,
  getFinanceSettings,
  getGeneralLedger,
  getJournal,
  getProfitAndLoss,
  getTrialBalance,
  hardClosePeriod,
  initializeFinance,
  listAccounts,
  listFiscalYears,
  listJournals,
  listPeriods,
  postJournal,
  reopenPeriod,
  reverseJournal,
  softClosePeriod,
  updateAccount,
  updateJournal,
} from "@/services/finance";
import type {
  AccountCreatePayload,
  AccountListParams,
  AccountUpdatePayload,
  FinanceInitializePayload,
  FiscalPeriodStatus,
  FiscalYearCreatePayload,
  GeneralLedgerParams,
  JournalEntryCreatePayload,
  JournalEntryUpdatePayload,
  JournalListParams,
  JournalPostPayload,
  JournalReversePayload,
  PeriodReopenPayload,
  ProfitAndLossParams,
  TrialBalanceParams,
  VersionActionPayload,
} from "@/types/finance";

export const financeQueryKeys = {
  root: (tenantId: string | null) => ["finance", tenantId ?? "none"] as const,
  settings: (tenantId: string | null) =>
    ["finance", tenantId ?? "none", "settings"] as const,
  accounts: (tenantId: string | null, params: AccountListParams = {}) =>
    ["finance", tenantId ?? "none", "accounts", params] as const,
  fiscalYears: (tenantId: string | null, includePeriods = true) =>
    ["finance", tenantId ?? "none", "fiscal-years", includePeriods] as const,
  periods: (
    tenantId: string | null,
    params: { fiscal_year_id?: string; status?: FiscalPeriodStatus } = {}
  ) => ["finance", tenantId ?? "none", "periods", params] as const,
  journals: (tenantId: string | null, params: JournalListParams = {}) =>
    ["finance", tenantId ?? "none", "journals", params] as const,
  journalDetail: (tenantId: string | null, entryId: string) =>
    ["finance", tenantId ?? "none", "journals", entryId] as const,
  trialBalance: (tenantId: string | null, params: TrialBalanceParams) =>
    ["finance", tenantId ?? "none", "reports", "trial-balance", params] as const,
  generalLedger: (tenantId: string | null, params: GeneralLedgerParams) =>
    ["finance", tenantId ?? "none", "reports", "general-ledger", params] as const,
  profitAndLoss: (tenantId: string | null, params: ProfitAndLossParams) =>
    ["finance", tenantId ?? "none", "reports", "profit-and-loss", params] as const,
  balanceSheet: (tenantId: string | null, asOfDate: string) =>
    ["finance", tenantId ?? "none", "reports", "balance-sheet", asOfDate] as const,
};

function invalidateFinanceScopes(
  queryClient: ReturnType<typeof useQueryClient>,
  tenantId: string | null,
  scopes: Array<"settings" | "accounts" | "fiscal-years" | "periods" | "journals" | "reports">
) {
  const root = tenantId ?? "none";
  for (const scope of scopes) {
    void queryClient.invalidateQueries({ queryKey: ["finance", root, scope] });
  }
}

// --- Settings & Initialization ---

export function useFinanceSettings(enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: financeQueryKeys.settings(tenantId),
    queryFn: ({ signal }) => getFinanceSettings(signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useInitializeFinance() {
  const tenantId = useActiveTenantId();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: FinanceInitializePayload;
      idempotencyKey?: string;
    }) => initializeFinance(payload, idempotencyKey),
    onSuccess: () => {
      invalidateFinanceScopes(queryClient, tenantId, [
        "settings",
        "accounts",
        "fiscal-years",
        "periods",
      ]);
      void queryClient.invalidateQueries({
        queryKey: ["inventory", tenantId ?? "none", "org-settings"],
      });
    },
  });
}

// --- Chart of Accounts ---

export function useFinanceAccounts(
  params: AccountListParams = {},
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: financeQueryKeys.accounts(tenantId, params),
    queryFn: ({ signal }) => listAccounts(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useCreateAccount() {
  const tenantId = useActiveTenantId();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: AccountCreatePayload;
      idempotencyKey?: string;
    }) => createAccount(payload, idempotencyKey),
    onSuccess: () => invalidateFinanceScopes(queryClient, tenantId, ["accounts"]),
  });
}

export function useUpdateAccount() {
  const tenantId = useActiveTenantId();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      accountId,
      payload,
    }: {
      accountId: string;
      payload: AccountUpdatePayload;
    }) => updateAccount(accountId, payload),
    onSuccess: () =>
      invalidateFinanceScopes(queryClient, tenantId, ["accounts", "journals", "reports"]),
  });
}

export function useDeleteAccount() {
  const tenantId = useActiveTenantId();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      accountId,
      expectedVersion,
    }: {
      accountId: string;
      expectedVersion: number;
    }) => deleteAccount(accountId, expectedVersion),
    onSuccess: () => invalidateFinanceScopes(queryClient, tenantId, ["accounts"]),
  });
}

// --- Fiscal Years & Periods ---

export function useFiscalYears(includePeriods = true, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: financeQueryKeys.fiscalYears(tenantId, includePeriods),
    queryFn: ({ signal }) => listFiscalYears(includePeriods, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useFinancePeriods(
  params: { fiscal_year_id?: string; status?: FiscalPeriodStatus } = {},
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: financeQueryKeys.periods(tenantId, params),
    queryFn: ({ signal }) => listPeriods(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useCreateFiscalYear() {
  const tenantId = useActiveTenantId();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: FiscalYearCreatePayload;
      idempotencyKey?: string;
    }) => createFiscalYear(payload, idempotencyKey),
    onSuccess: () =>
      invalidateFinanceScopes(queryClient, tenantId, ["settings", "fiscal-years", "periods"]),
  });
}

export function useCloseFiscalYear() {
  const tenantId = useActiveTenantId();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      fyId,
      payload,
      idempotencyKey,
    }: {
      fyId: string;
      payload: VersionActionPayload;
      idempotencyKey?: string;
    }) => closeFiscalYear(fyId, payload, idempotencyKey),
    onSuccess: () =>
      invalidateFinanceScopes(queryClient, tenantId, ["fiscal-years", "periods"]),
  });
}

export function useSoftClosePeriod() {
  const tenantId = useActiveTenantId();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      periodId,
      payload,
      idempotencyKey,
    }: {
      periodId: string;
      payload: VersionActionPayload;
      idempotencyKey?: string;
    }) => softClosePeriod(periodId, payload, idempotencyKey),
    onSuccess: () =>
      invalidateFinanceScopes(queryClient, tenantId, ["fiscal-years", "periods"]),
  });
}

export function useHardClosePeriod() {
  const tenantId = useActiveTenantId();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      periodId,
      payload,
      idempotencyKey,
    }: {
      periodId: string;
      payload: VersionActionPayload;
      idempotencyKey?: string;
    }) => hardClosePeriod(periodId, payload, idempotencyKey),
    onSuccess: () =>
      invalidateFinanceScopes(queryClient, tenantId, ["fiscal-years", "periods"]),
  });
}

export function useReopenPeriod() {
  const tenantId = useActiveTenantId();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      periodId,
      payload,
      idempotencyKey,
    }: {
      periodId: string;
      payload: PeriodReopenPayload;
      idempotencyKey?: string;
    }) => reopenPeriod(periodId, payload, idempotencyKey),
    onSuccess: () =>
      invalidateFinanceScopes(queryClient, tenantId, ["fiscal-years", "periods"]),
  });
}

// --- Journal Entries ---

export function useFinanceJournals(
  params: JournalListParams = {},
  enabled = true
) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: financeQueryKeys.journals(tenantId, params),
    queryFn: ({ signal }) => listJournals(params, signal),
    enabled: Boolean(tenantId && enabled),
  });
}

export function useFinanceJournalDetail(entryId: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: financeQueryKeys.journalDetail(tenantId, entryId),
    queryFn: ({ signal }) => getJournal(entryId, signal),
    enabled: Boolean(tenantId && entryId && enabled),
  });
}

export function useCreateJournal() {
  const tenantId = useActiveTenantId();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      payload,
      idempotencyKey,
    }: {
      payload: JournalEntryCreatePayload;
      idempotencyKey?: string;
    }) => createJournal(payload, idempotencyKey),
    onSuccess: () => invalidateFinanceScopes(queryClient, tenantId, ["journals"]),
  });
}

export function useUpdateJournal() {
  const tenantId = useActiveTenantId();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      entryId,
      payload,
    }: {
      entryId: string;
      payload: JournalEntryUpdatePayload;
    }) => updateJournal(entryId, payload),
    onSuccess: () => invalidateFinanceScopes(queryClient, tenantId, ["journals"]),
  });
}

export function useDeleteJournal() {
  const tenantId = useActiveTenantId();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      entryId,
      expectedVersion,
    }: {
      entryId: string;
      expectedVersion: number;
    }) => deleteJournal(entryId, expectedVersion),
    onSuccess: () => invalidateFinanceScopes(queryClient, tenantId, ["journals"]),
  });
}

export function usePostJournal() {
  const tenantId = useActiveTenantId();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      entryId,
      payload,
      idempotencyKey,
    }: {
      entryId: string;
      payload: JournalPostPayload;
      idempotencyKey?: string;
    }) => postJournal(entryId, payload, idempotencyKey),
    onSuccess: () =>
      invalidateFinanceScopes(queryClient, tenantId, ["settings", "accounts", "journals", "reports"]),
  });
}

export function useReverseJournal() {
  const tenantId = useActiveTenantId();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      entryId,
      payload,
      idempotencyKey,
    }: {
      entryId: string;
      payload: JournalReversePayload;
      idempotencyKey?: string;
    }) => reverseJournal(entryId, payload, idempotencyKey),
    onSuccess: () =>
      invalidateFinanceScopes(queryClient, tenantId, ["accounts", "journals", "reports"]),
  });
}

// --- Financial Reports ---

export function useTrialBalance(params: TrialBalanceParams, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: financeQueryKeys.trialBalance(tenantId, params),
    queryFn: ({ signal }) => getTrialBalance(params, signal),
    enabled: Boolean(tenantId && params.to_date && enabled),
  });
}

export function useGeneralLedger(params: GeneralLedgerParams, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: financeQueryKeys.generalLedger(tenantId, params),
    queryFn: ({ signal }) => getGeneralLedger(params, signal),
    enabled: Boolean(
      tenantId && params.account_id && params.from_date && params.to_date && enabled
    ),
  });
}

export function useProfitAndLoss(params: ProfitAndLossParams, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: financeQueryKeys.profitAndLoss(tenantId, params),
    queryFn: ({ signal }) => getProfitAndLoss(params, signal),
    enabled: Boolean(tenantId && params.from_date && params.to_date && enabled),
  });
}

export function useBalanceSheet(asOfDate: string, enabled = true) {
  const tenantId = useActiveTenantId();
  return useQuery({
    queryKey: financeQueryKeys.balanceSheet(tenantId, asOfDate),
    queryFn: ({ signal }) => getBalanceSheet(asOfDate, signal),
    enabled: Boolean(tenantId && asOfDate && enabled),
  });
}
