"use client";

import { Download } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import {
  FINANCE_PERMS,
  FinanceFeedback,
  downloadCsvContent,
} from "@/components/finance/finance-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { formatMoney } from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { DateInput } from "@/components/ui/date-input";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Label } from "@/components/ui/label";
import { Pagination } from "@/components/ui/pagination";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import {
  useBalanceSheet,
  useFinanceAccounts,
  useGeneralLedger,
  useProfitAndLoss,
  useTrialBalance,
} from "@/hooks/use-finance";
import { exportTrialBalanceCsv } from "@/services/finance";
import { toast } from "@/stores/toast-store";

type ReportTab = "trial_balance" | "general_ledger" | "pnl" | "balance_sheet";
const GL_LIMIT = 50;

export default function FinancialReportsPage() {
  const { hasPermission } = useAuth();
  const canExport = hasPermission(FINANCE_PERMS.REPORTS_EXPORT);
  const canReadAccounts = hasPermission(FINANCE_PERMS.ACCOUNTS_READ);

  const todayIso = new Date().toISOString().slice(0, 10);
  const yearStartIso = `${todayIso.slice(0, 4)}-01-01`;

  const [tab, setTab] = useState<ReportTab>("trial_balance");
  const [fromDate, setFromDate] = useState(yearStartIso);
  const [toDate, setToDate] = useState(todayIso);
  const [asOfDate, setAsOfDate] = useState(todayIso);
  const [glAccountId, setGlAccountId] = useState("");
  const [glOffset, setGlOffset] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [errorObj, setErrorObj] = useState<unknown>(null);

  const accountsQuery = useFinanceAccounts(
    { is_group: false, limit: 100 },
    canReadAccounts && tab === "general_ledger"
  );
  const tbQuery = useTrialBalance(
    { from_date: fromDate || undefined, to_date: toDate },
    tab === "trial_balance"
  );
  const glQuery = useGeneralLedger(
    {
      account_id: glAccountId,
      from_date: fromDate,
      to_date: toDate,
      limit: GL_LIMIT,
      offset: glOffset,
    },
    tab === "general_ledger" && Boolean(glAccountId)
  );
  const pnlQuery = useProfitAndLoss(
    { from_date: fromDate, to_date: toDate },
    tab === "pnl"
  );
  const bsQuery = useBalanceSheet(asOfDate, tab === "balance_sheet");

  async function handleExportTb() {
    setErrorObj(null);
    setExporting(true);
    try {
      const csv = await exportTrialBalanceCsv({
        from_date: fromDate || undefined,
        to_date: toDate,
      });
      downloadCsvContent("trial-balance.csv", csv);
      toast({ title: "Trial Balance CSV exported.", variant: "success" });
    } catch (err) {
      setErrorObj(err);
    } finally {
      setExporting(false);
    }
  }

  return (
    <FinanceRouteGuard
      permission={FINANCE_PERMS.REPORTS_READ}
      title="Financial Reports"
    >
      <div className="space-y-6">
        <Breadcrumbs
          items={[
            { label: "Finance", href: "/finance" },
            { label: "Financial Reports" },
          ]}
        />
        <PageHeader
          title="Financial Reports"
          description="Accrual statements strictly in your organization's functional currency, calculated by posting date."
          actions={
            tab === "trial_balance" && canExport ? (
              <Button
                type="button"
                variant="outline"
                className="min-h-[44px] sm:min-h-0"
                disabled={exporting}
                onClick={() => void handleExportTb()}
              >
                <Download className="mr-1.5 h-4 w-4" />
                {exporting ? "Exporting..." : "Export CSV"}
              </Button>
            ) : null
          }
        />

        <FinanceFeedback error={errorObj} fallback="Report export failed." />

        <div className="flex flex-wrap items-center justify-between gap-4">
          <SegmentedControl
            label="Financial report type"
            value={tab}
            onValueChange={(next) => {
              setTab(next as ReportTab);
              setErrorObj(null);
            }}
            options={[
              { value: "trial_balance", label: "Trial Balance" },
              { value: "general_ledger", label: "General Ledger" },
              { value: "pnl", label: "Profit & Loss" },
              { value: "balance_sheet", label: "Balance Sheet" },
            ]}
          />
        </div>

        <Card>
          <CardContent className="flex flex-wrap items-end gap-4 p-4">
            {tab === "balance_sheet" ? (
              <div className="space-y-1.5">
                <Label htmlFor="bs-as-of">As of Date</Label>
                <DateInput
                  id="bs-as-of"
                  value={asOfDate}
                  onChange={(e) => setAsOfDate(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
            ) : (
              <>
                {tab === "general_ledger" ? (
                  <div className="min-w-[240px] flex-1 space-y-1.5">
                    <Label htmlFor="gl-account">GL Account</Label>
                    <Select
                      id="gl-account"
                      value={glAccountId}
                      onChange={(e) => {
                        setGlAccountId(e.target.value);
                        setGlOffset(0);
                      }}
                      className="min-h-[44px] sm:min-h-0"
                    >
                      <option value="">Select account...</option>
                      {(accountsQuery.data?.items ?? []).map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.code} — {a.name}
                        </option>
                      ))}
                    </Select>
                  </div>
                ) : null}
                <div className="space-y-1.5">
                  <Label htmlFor="rpt-from">From Date</Label>
                  <DateInput
                    id="rpt-from"
                    value={fromDate}
                    onChange={(e) => {
                      setFromDate(e.target.value);
                      setGlOffset(0);
                    }}
                    className="min-h-[44px] sm:min-h-0"
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="rpt-to">To Date</Label>
                  <DateInput
                    id="rpt-to"
                    value={toDate}
                    onChange={(e) => {
                      setToDate(e.target.value);
                      setGlOffset(0);
                    }}
                    className="min-h-[44px] sm:min-h-0"
                  />
                </div>
              </>
            )}
          </CardContent>
        </Card>

        {/* Trial Balance */}
        {tab === "trial_balance" ? (
          tbQuery.isLoading ? (
            <Skeleton className="h-64 w-full" />
          ) : tbQuery.isError ? (
            <ErrorState
              title="Unable to load Trial Balance"
              message={tbQuery.error instanceof Error ? tbQuery.error.message : "Error"}
              onRetry={() => void tbQuery.refetch()}
            />
          ) : !tbQuery.data || tbQuery.data.rows.length === 0 ? (
            <EmptyState
              title="No posted activity"
              description="Post balanced journals to populate the Trial Balance."
            />
          ) : (
            <Card>
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <CardTitle className="text-base">
                    Trial Balance ({tbQuery.data.currency})
                  </CardTitle>
                  <Badge variant={tbQuery.data.is_balanced ? "success" : "danger"}>
                    {tbQuery.data.is_balanced ? "Balanced" : "Out of Balance"}
                  </Badge>
                </div>
              </CardHeader>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[780px] text-left text-sm">
                  <thead className="border-y border-border bg-surface-subtle text-xs font-medium uppercase tracking-wide text-muted-foreground">
                    <tr>
                      <th className="px-4 py-3">Account</th>
                      <th className="px-4 py-3 text-right">Opening Dr</th>
                      <th className="px-4 py-3 text-right">Opening Cr</th>
                      <th className="px-4 py-3 text-right">Period Dr</th>
                      <th className="px-4 py-3 text-right">Period Cr</th>
                      <th className="px-4 py-3 text-right">Closing Dr</th>
                      <th className="px-4 py-3 text-right">Closing Cr</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border tabular-nums">
                    {tbQuery.data.rows.map((r) => (
                      <tr key={r.account_id}>
                        <td className="px-4 py-2.5">
                          <span className="mr-2 font-mono text-xs text-muted-foreground">
                            {r.account_code}
                          </span>
                          {r.account_name}
                        </td>
                        <td className="px-4 py-2.5 text-right">{formatMoney(r.opening_debit, tbQuery.data.currency)}</td>
                        <td className="px-4 py-2.5 text-right">{formatMoney(r.opening_credit, tbQuery.data.currency)}</td>
                        <td className="px-4 py-2.5 text-right">{formatMoney(r.period_debit, tbQuery.data.currency)}</td>
                        <td className="px-4 py-2.5 text-right">{formatMoney(r.period_credit, tbQuery.data.currency)}</td>
                        <td className="px-4 py-2.5 text-right font-medium">{formatMoney(r.closing_debit, tbQuery.data.currency)}</td>
                        <td className="px-4 py-2.5 text-right font-medium">{formatMoney(r.closing_credit, tbQuery.data.currency)}</td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot className="border-t border-border bg-surface-subtle font-semibold tabular-nums">
                    <tr>
                      <td className="px-4 py-3">Totals</td>
                      <td className="px-4 py-3 text-right">{formatMoney(tbQuery.data.total_opening_debit, tbQuery.data.currency)}</td>
                      <td className="px-4 py-3 text-right">{formatMoney(tbQuery.data.total_opening_credit, tbQuery.data.currency)}</td>
                      <td className="px-4 py-3 text-right">{formatMoney(tbQuery.data.total_period_debit, tbQuery.data.currency)}</td>
                      <td className="px-4 py-3 text-right">{formatMoney(tbQuery.data.total_period_credit, tbQuery.data.currency)}</td>
                      <td className="px-4 py-3 text-right">{formatMoney(tbQuery.data.total_closing_debit, tbQuery.data.currency)}</td>
                      <td className="px-4 py-3 text-right">{formatMoney(tbQuery.data.total_closing_credit, tbQuery.data.currency)}</td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            </Card>
          )
        ) : null}

        {/* General Ledger */}
        {tab === "general_ledger" ? (
          !glAccountId ? (
            <EmptyState
              title="Select a GL account"
              description="Choose an account above to view chronological ledger lines and running balances."
            />
          ) : glQuery.isLoading ? (
            <Skeleton className="h-64 w-full" />
          ) : glQuery.isError ? (
            <ErrorState
              title="Unable to load General Ledger"
              message={glQuery.error instanceof Error ? glQuery.error.message : "Error"}
              onRetry={() => void glQuery.refetch()}
            />
          ) : glQuery.data ? (
            <Card>
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <CardTitle className="text-base">
                    {glQuery.data.account_code} — {glQuery.data.account_name}
                  </CardTitle>
                  <div className="flex flex-wrap gap-4 text-sm tabular-nums">
                    <span>
                      Opening:{" "}
                      <strong>{formatMoney(glQuery.data.opening_balance, glQuery.data.currency)}</strong>
                    </span>
                    <span>
                      Closing:{" "}
                      <strong>{formatMoney(glQuery.data.closing_balance, glQuery.data.currency)}</strong>
                    </span>
                  </div>
                </div>
              </CardHeader>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[740px] text-left text-sm">
                  <thead className="border-y border-border bg-surface-subtle text-xs font-medium uppercase tracking-wide text-muted-foreground">
                    <tr>
                      <th className="px-4 py-3">Date</th>
                      <th className="px-4 py-3">Entry #</th>
                      <th className="px-4 py-3">Description</th>
                      <th className="px-4 py-3 text-right">Debit</th>
                      <th className="px-4 py-3 text-right">Credit</th>
                      <th className="px-4 py-3 text-right">Running Balance</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border tabular-nums">
                    {glQuery.data.rows.map((r, i) => (
                      <tr key={`${r.entry_id}-${i}`}>
                        <td className="px-4 py-2.5 text-muted-foreground">{r.posting_date}</td>
                        <td className="px-4 py-2.5 font-mono text-xs">
                          <Link
                            href={`/finance/journals/${r.entry_id}`}
                            className="text-brand hover:underline"
                          >
                            {r.entry_number}
                          </Link>
                        </td>
                        <td className="max-w-[260px] truncate px-4 py-2.5">
                          {r.memo ?? r.description}
                        </td>
                        <td className="px-4 py-2.5 text-right">{formatMoney(r.debit_amount, glQuery.data.currency)}</td>
                        <td className="px-4 py-2.5 text-right">{formatMoney(r.credit_amount, glQuery.data.currency)}</td>
                        <td className="px-4 py-2.5 text-right font-semibold">{formatMoney(r.running_balance, glQuery.data.currency)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Pagination
                total={glQuery.data.total_rows}
                limit={GL_LIMIT}
                offset={glOffset}
                visibleCount={glQuery.data.rows.length}
                itemLabel="entries"
                onOffsetChange={setGlOffset}
              />
            </Card>
          ) : null
        ) : null}

        {/* Profit & Loss */}
        {tab === "pnl" ? (
          pnlQuery.isLoading ? (
            <Skeleton className="h-64 w-full" />
          ) : pnlQuery.isError ? (
            <ErrorState
              title="Unable to load Profit & Loss"
              message={pnlQuery.error instanceof Error ? pnlQuery.error.message : "Error"}
              onRetry={() => void pnlQuery.refetch()}
            />
          ) : pnlQuery.data ? (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">
                  Profit &amp; Loss ({pnlQuery.data.currency}) · {pnlQuery.data.from_date} to {pnlQuery.data.to_date}
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-6">
                <div className="space-y-2">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    Revenue
                  </h3>
                  <div className="divide-y divide-border rounded-lg border border-border">
                    {pnlQuery.data.revenue_rows.map((r) => (
                      <div key={r.account_id} className="flex justify-between px-4 py-2 text-sm tabular-nums">
                        <span>{r.account_code} — {r.account_name}</span>
                        <span>{formatMoney(r.amount, pnlQuery.data.currency)}</span>
                      </div>
                    ))}
                    <div className="flex justify-between bg-surface-subtle px-4 py-2.5 text-sm font-semibold tabular-nums">
                      <span>Total Revenue</span>
                      <span>{formatMoney(pnlQuery.data.total_revenue, pnlQuery.data.currency)}</span>
                    </div>
                  </div>
                </div>

                <div className="space-y-2">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    Expenses
                  </h3>
                  <div className="divide-y divide-border rounded-lg border border-border">
                    {pnlQuery.data.expense_rows.map((r) => (
                      <div key={r.account_id} className="flex justify-between px-4 py-2 text-sm tabular-nums">
                        <span>{r.account_code} — {r.account_name}</span>
                        <span>{formatMoney(r.amount, pnlQuery.data.currency)}</span>
                      </div>
                    ))}
                    <div className="flex justify-between bg-surface-subtle px-4 py-2.5 text-sm font-semibold tabular-nums">
                      <span>Total Expenses</span>
                      <span>{formatMoney(pnlQuery.data.total_expenses, pnlQuery.data.currency)}</span>
                    </div>
                  </div>
                </div>

                <div className="flex items-center justify-between rounded-lg border border-border bg-surface-subtle px-4 py-3 text-base font-bold tabular-nums">
                  <span>Net Income</span>
                  <span>{formatMoney(pnlQuery.data.net_income, pnlQuery.data.currency)}</span>
                </div>
              </CardContent>
            </Card>
          ) : null
        ) : null}

        {/* Balance Sheet */}
        {tab === "balance_sheet" ? (
          bsQuery.isLoading ? (
            <Skeleton className="h-64 w-full" />
          ) : bsQuery.isError ? (
            <ErrorState
              title="Unable to load Balance Sheet"
              message={bsQuery.error instanceof Error ? bsQuery.error.message : "Error"}
              onRetry={() => void bsQuery.refetch()}
            />
          ) : bsQuery.data ? (
            <Card>
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <CardTitle className="text-base">
                    Balance Sheet ({bsQuery.data.currency}) as of {bsQuery.data.as_of_date}
                  </CardTitle>
                  <Badge variant={bsQuery.data.is_balanced ? "success" : "danger"}>
                    {bsQuery.data.is_balanced ? "Assets = Liabilities + Equity" : "Unbalanced"}
                  </Badge>
                </div>
              </CardHeader>
              <CardContent className="space-y-6">
                {(
                  [
                    ["Assets", bsQuery.data.asset_rows, bsQuery.data.total_assets],
                    ["Liabilities", bsQuery.data.liability_rows, bsQuery.data.total_liabilities],
                  ] as const
                ).map(([label, rows, totalVal]) => (
                  <div key={label} className="space-y-2">
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      {label}
                    </h3>
                    <div className="divide-y divide-border rounded-lg border border-border">
                      {rows.map((r) => (
                        <div key={r.account_id} className="flex justify-between px-4 py-2 text-sm tabular-nums">
                          <span>{r.account_code} — {r.account_name}</span>
                          <span>{formatMoney(r.amount, bsQuery.data.currency)}</span>
                        </div>
                      ))}
                      <div className="flex justify-between bg-surface-subtle px-4 py-2.5 text-sm font-semibold tabular-nums">
                        <span>Total {label}</span>
                        <span>{formatMoney(totalVal, bsQuery.data.currency)}</span>
                      </div>
                    </div>
                  </div>
                ))}

                <div className="space-y-2">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    Equity
                  </h3>
                  <div className="divide-y divide-border rounded-lg border border-border text-sm tabular-nums">
                    {bsQuery.data.equity_rows.map((r) => (
                      <div key={r.account_id} className="flex justify-between px-4 py-2">
                        <span>{r.account_code} — {r.account_name}</span>
                        <span>{formatMoney(r.amount, bsQuery.data.currency)}</span>
                      </div>
                    ))}
                    <div className="flex justify-between px-4 py-2 text-muted-foreground">
                      <span>Posted Equity</span>
                      <span>{formatMoney(bsQuery.data.posted_equity, bsQuery.data.currency)}</span>
                    </div>
                    <div className="flex justify-between px-4 py-2 text-muted-foreground">
                      <span>Prior Years Unclosed Earnings</span>
                      <span>{formatMoney(bsQuery.data.prior_years_unclosed_earnings, bsQuery.data.currency)}</span>
                    </div>
                    <div className="flex justify-between px-4 py-2 text-muted-foreground">
                      <span>Current Year Net Income</span>
                      <span>{formatMoney(bsQuery.data.current_year_net_income, bsQuery.data.currency)}</span>
                    </div>
                    <div className="flex justify-between bg-surface-subtle px-4 py-2.5 font-semibold">
                      <span>Total Equity</span>
                      <span>{formatMoney(bsQuery.data.total_equity, bsQuery.data.currency)}</span>
                    </div>
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-surface-subtle px-4 py-3 text-base font-bold tabular-nums">
                  <span>Total Liabilities &amp; Equity</span>
                  <span>{formatMoney(bsQuery.data.total_liabilities_and_equity, bsQuery.data.currency)}</span>
                </div>
              </CardContent>
            </Card>
          ) : null
        ) : null}
      </div>
    </FinanceRouteGuard>
  );
}
