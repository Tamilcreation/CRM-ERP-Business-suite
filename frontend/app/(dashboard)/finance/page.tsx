"use client";

import {
  ArrowRight,
  BookOpen,
  CalendarDays,
  CheckCircle2,
  Landmark,
  Scale,
  ScrollText,
  ShieldAlert,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import {
  FINANCE_MONTH_OPTIONS,
  FINANCE_PERMS,
  FinanceFeedback,
  SUPPORTED_GL_CURRENCY_OPTIONS,
} from "@/components/finance/finance-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import { useFinanceSettings, useInitializeFinance } from "@/hooks/use-finance";
import { toast } from "@/stores/toast-store";

const OVERVIEW_ANY_PERMS = [
  FINANCE_PERMS.SETTINGS_READ,
  FINANCE_PERMS.ACCOUNTS_READ,
  FINANCE_PERMS.PERIODS_READ,
  FINANCE_PERMS.JOURNALS_READ,
  FINANCE_PERMS.REPORTS_READ,
] as const;

export default function FinanceOverviewPage() {
  const { hasPermission } = useAuth();
  const canReadSettings = hasPermission(FINANCE_PERMS.SETTINGS_READ);
  const canInitialize =
    hasPermission(FINANCE_PERMS.ACCOUNTS_MANAGE) &&
    hasPermission(FINANCE_PERMS.PERIODS_MANAGE);

  const settingsQuery = useFinanceSettings(canReadSettings);
  const initMutation = useInitializeFinance();
  const initIntent = useIdempotencyIntent();

  const [functionalCurrency, setFunctionalCurrency] = useState("USD");
  const [startMonth, setStartMonth] = useState("1");
  const [startYear, setStartYear] = useState(
    String(new Date().getUTCFullYear())
  );
  const [seedCoa, setSeedCoa] = useState(true);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [errorObj, setErrorObj] = useState<unknown>(null);

  async function handleConfirmInit() {
    setErrorObj(null);
    const parsedYear = Number(startYear);
    if (!Number.isInteger(parsedYear) || parsedYear < 2020 || parsedYear > 9999) {
      setErrorObj(new Error("Initial fiscal year start year must be between 2020 and 9999."));
      setConfirmOpen(false);
      return;
    }
    try {
      const result = await initIntent.runOnce((idempotencyKey) =>
        initMutation.mutateAsync({
          payload: {
            functional_currency: functionalCurrency,
            fiscal_year_start_month: Number(startMonth),
            initial_fiscal_year_start_year: parsedYear,
            seed_coa_template: seedCoa,
          },
          idempotencyKey,
        })
      );
      if (result) {
        toast({
          title: `Finance GL initialized (${result.settings.gl_functional_currency}, ${result.accounts_created} accounts, ${result.periods_created} periods).`,
          variant: "success",
        });
      }
      setConfirmOpen(false);
    } catch (err) {
      setErrorObj(err);
      setConfirmOpen(false);
    }
  }

  const settings = settingsQuery.data;
  const isInitialized = Boolean(settings?.gl_initialized_at);
  const monthLabel =
    FINANCE_MONTH_OPTIONS.find(
      (m) => Number(m.value) === (settings?.fiscal_year_start_month ?? 1)
    )?.label ?? `Month ${settings?.fiscal_year_start_month ?? 1}`;

  return (
    <FinanceRouteGuard
      anyPermissions={OVERVIEW_ANY_PERMS}
      title="Finance & General Ledger"
    >
      <div className="space-y-6">
        <Breadcrumbs items={[{ label: "Finance" }]} />
        <PageHeader
          title="Finance & General Ledger"
          description="Accrual double-entry accounting foundation, Chart of Accounts, fiscal periods, journals, and financial statements."
        />

        <FinanceFeedback
          error={errorObj ?? (settingsQuery.isError ? settingsQuery.error : null)}
          fallback="Failed to load finance settings."
          onReload={() => void settingsQuery.refetch()}
        />

        {canReadSettings && settingsQuery.isLoading ? (
          <Skeleton className="h-44 w-full" />
        ) : null}

        {canReadSettings && settings && !isInitialized ? (
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <CardTitle className="flex items-center gap-2">
                    <Landmark className="h-5 w-5 text-brand" />
                    Initialize Finance &amp; General Ledger
                  </CardTitle>
                  <CardDescription>
                    Explicit opt-in setup for this organization. Select functional currency, fiscal year start month, and optional SMB Chart of Accounts template.
                  </CardDescription>
                </div>
                <Badge variant="warning">Not Initialized</Badge>
              </div>
            </CardHeader>
            <CardContent className="space-y-5">
              <div
                role="note"
                className="flex items-start gap-2.5 rounded-lg border border-warning-border bg-warning-subtle p-3.5 text-sm text-warning-subtle-foreground"
              >
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
                <div className="space-y-1">
                  <p className="font-medium">No automatic historical postings</p>
                  <p>
                    Initializing Finance never posts existing Sales, Inventory, or Procurement transactions retrospectively. After setup, record your cutover balances using an explicit Opening Balance Journal entry.
                  </p>
                </div>
              </div>

              {canInitialize ? (
                <>
                  <div className="grid gap-4 sm:grid-cols-3">
                    <div className="space-y-1.5">
                      <Label htmlFor="init-currency">Functional GL Currency</Label>
                      <Select
                        id="init-currency"
                        value={functionalCurrency}
                        onChange={(e) => setFunctionalCurrency(e.target.value)}
                        className="min-h-[44px] sm:min-h-0"
                      >
                        {SUPPORTED_GL_CURRENCY_OPTIONS.map((opt) => (
                          <option key={opt.value} value={opt.value}>
                            {opt.label}
                          </option>
                        ))}
                      </Select>
                      <p className="text-xs text-muted-foreground">
                        Single 2-decimal functional currency per organization. Locked once posted journals exist.
                      </p>
                    </div>

                    <div className="space-y-1.5">
                      <Label htmlFor="init-start-month">Fiscal Year Start Month</Label>
                      <Select
                        id="init-start-month"
                        value={startMonth}
                        onChange={(e) => setStartMonth(e.target.value)}
                        className="min-h-[44px] sm:min-h-0"
                      >
                        {FINANCE_MONTH_OPTIONS.map((opt) => (
                          <option key={opt.value} value={opt.value}>
                            {opt.label}
                          </option>
                        ))}
                      </Select>
                      <p className="text-xs text-muted-foreground">
                        Generates exactly 12 monthly periods. Locked once fiscal years exist.
                      </p>
                    </div>

                    <div className="space-y-1.5">
                      <Label htmlFor="init-start-year">Initial Fiscal Year</Label>
                      <Input
                        id="init-start-year"
                        type="number"
                        min={2020}
                        max={9999}
                        value={startYear}
                        onChange={(e) => setStartYear(e.target.value)}
                        className="min-h-[44px] sm:min-h-0"
                      />
                      <p className="text-xs text-muted-foreground">
                        Starting calendar year (e.g. 2026 + April creates FY2026-27).
                      </p>
                    </div>
                  </div>

                  <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-border bg-surface-subtle p-4">
                    <input
                      type="checkbox"
                      checked={seedCoa}
                      onChange={(e) => setSeedCoa(e.target.checked)}
                      className="mt-1 h-4 w-4 accent-brand"
                    />
                    <span className="space-y-0.5 text-sm">
                      <span className="block font-medium text-foreground">
                        Seed generic SMB Chart of Accounts template
                      </span>
                      <span className="block text-xs text-muted-foreground">
                        Creates standard Asset, Liability, Equity, Revenue, Expense, and contra accounts (including control accounts for future AR/AP integration).
                      </span>
                    </span>
                  </label>

                  <div className="flex flex-wrap justify-end gap-3">
                    <Button
                      type="button"
                      className="min-h-[44px] sm:min-h-0"
                      disabled={initMutation.isPending}
                      onClick={() => setConfirmOpen(true)}
                    >
                      {initMutation.isPending ? "Initializing..." : "Initialize Finance GL"}
                    </Button>
                  </div>
                </>
              ) : (
                <p className="text-sm text-muted-foreground">
                  Initialization requires both <code>finance:accounts:manage</code> and{" "}
                  <code>finance:periods:manage</code>.
                </p>
              )}
            </CardContent>
          </Card>
        ) : null}

        {canReadSettings && settings && isInitialized ? (
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <CardTitle className="flex items-center gap-2">
                    <CheckCircle2 className="h-5 w-5 text-success" />
                    General Ledger Active
                  </CardTitle>
                  <CardDescription>
                    Accrual accounting initialized without retrospective historical postings.
                  </CardDescription>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="teal" className="tabular-nums">
                    {settings.gl_functional_currency}
                  </Badge>
                  <Badge
                    variant={settings.allow_self_posting_journal ? "warning" : "success"}
                  >
                    {settings.allow_self_posting_journal
                      ? "Self-posting enabled"
                      : "SoD enforced"}
                  </Badge>
                </div>
              </div>
            </CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-3">
              <div className="rounded-lg border border-border bg-surface-subtle p-3.5">
                <p className="text-xs text-muted-foreground">Accounting Basis</p>
                <p className="mt-1 text-sm font-semibold capitalize text-foreground">
                  {settings.accounting_basis}
                </p>
              </div>
              <div className="rounded-lg border border-border bg-surface-subtle p-3.5">
                <p className="text-xs text-muted-foreground">Fiscal Year Cycle</p>
                <p className="mt-1 text-sm font-semibold text-foreground">
                  {monthLabel}
                </p>
              </div>
              <div className="rounded-lg border border-border bg-surface-subtle p-3.5">
                <p className="text-xs text-muted-foreground">Historical Postings</p>
                <p className="mt-1 text-sm font-semibold text-foreground">
                  {settings.has_posted_journals
                    ? "Posted journals exist (currency locked)"
                    : "No posted journals yet"}
                </p>
              </div>
            </CardContent>
          </Card>
        ) : null}

        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {hasPermission(FINANCE_PERMS.ACCOUNTS_READ) ? (
            <Link href="/finance/coa" className="block">
              <Card className="h-full transition-colors hover:border-brand/50">
                <CardHeader>
                  <BookOpen className="mb-1 h-5 w-5 text-brand" />
                  <CardTitle className="text-base">Chart of Accounts</CardTitle>
                  <CardDescription>
                    Hierarchical group, leaf, system, and contra accounts.
                  </CardDescription>
                </CardHeader>
                <CardContent className="flex items-center text-sm font-medium text-brand">
                  Open COA <ArrowRight className="ml-1 h-4 w-4" />
                </CardContent>
              </Card>
            </Link>
          ) : null}

          {hasPermission(FINANCE_PERMS.PERIODS_READ) ? (
            <Link href="/finance/periods" className="block">
              <Card className="h-full transition-colors hover:border-brand/50">
                <CardHeader>
                  <CalendarDays className="mb-1 h-5 w-5 text-brand" />
                  <CardTitle className="text-base">Fiscal Periods</CardTitle>
                  <CardDescription>
                    12 monthly periods, soft/hard close, and audited reopen.
                  </CardDescription>
                </CardHeader>
                <CardContent className="flex items-center text-sm font-medium text-brand">
                  Manage Periods <ArrowRight className="ml-1 h-4 w-4" />
                </CardContent>
              </Card>
            </Link>
          ) : null}

          {hasPermission(FINANCE_PERMS.JOURNALS_READ) ? (
            <Link href="/finance/journals" className="block">
              <Card className="h-full transition-colors hover:border-brand/50">
                <CardHeader>
                  <ScrollText className="mb-1 h-5 w-5 text-brand" />
                  <CardTitle className="text-base">Journal Entries</CardTitle>
                  <CardDescription>
                    Balanced drafts, SoD posting, and immutable reversals.
                  </CardDescription>
                </CardHeader>
                <CardContent className="flex items-center text-sm font-medium text-brand">
                  Open Journals <ArrowRight className="ml-1 h-4 w-4" />
                </CardContent>
              </Card>
            </Link>
          ) : null}

          {hasPermission(FINANCE_PERMS.REPORTS_READ) ? (
            <Link href="/finance/reports" className="block">
              <Card className="h-full transition-colors hover:border-brand/50">
                <CardHeader>
                  <Scale className="mb-1 h-5 w-5 text-brand" />
                  <CardTitle className="text-base">Financial Reports</CardTitle>
                  <CardDescription>
                    Trial Balance, GL detail, P&amp;L, and Balance Sheet.
                  </CardDescription>
                </CardHeader>
                <CardContent className="flex items-center text-sm font-medium text-brand">
                  View Reports <ArrowRight className="ml-1 h-4 w-4" />
                </CardContent>
              </Card>
            </Link>
          ) : null}
        </div>

        <ConfirmDialog
          open={confirmOpen}
          onClose={() => setConfirmOpen(false)}
          onConfirm={() => void handleConfirmInit()}
          title="Confirm Finance GL initialization?"
          description={`This initializes Finance GL in ${functionalCurrency} (accrual basis), starting in month ${startMonth} for fiscal year ${startYear}${seedCoa ? ", with the generic SMB Chart of Accounts template" : ""}. Existing operational transactions will NOT be posted retrospectively.`}
          confirmLabel="Confirm & Initialize"
          loading={initMutation.isPending}
        />
      </div>
    </FinanceRouteGuard>
  );
}
