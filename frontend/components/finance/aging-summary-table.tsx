"use client";

import { Eye } from "lucide-react";

import {
  formatAgingMoney,
  isNonZeroMoneyString,
} from "@/components/finance/aging-helpers";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Pagination } from "@/components/ui/pagination";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import type {
  AgingDomain,
  AgingPartySummaryRead,
  AgingTotalsRead,
} from "@/types/aging";

export interface AgingSummaryTableProps {
  domain: AgingDomain;
  items: AgingPartySummaryRead[];
  totals: AgingTotalsRead | undefined;
  currency: string | undefined;
  totalParties: number;
  limit: number;
  offset: number;
  isLoading: boolean;
  onPageChange: (nextOffset: number) => void;
  onPageSizeChange: (nextLimit: number) => void;
  onSelectParty: (party: AgingPartySummaryRead) => void;
}

const PAGE_SIZE_OPTIONS = [25, 50, 100, 200] as const;

export function AgingSummaryTable({
  domain,
  items,
  totals,
  currency,
  totalParties,
  limit,
  offset,
  isLoading,
  onPageChange,
  onPageSizeChange,
  onSelectParty,
}: AgingSummaryTableProps) {
  const partyLabel = domain === "ar" ? "Customer" : "Supplier";
  const displayCurrency = totals?.currency ?? currency;

  return (
    <Card>
      <CardHeader className="flex flex-col gap-3 pb-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <CardTitle className="text-base">
            {partyLabel} Aging Summary
          </CardTitle>
          <p className="text-xs text-muted-foreground">
            Server-paginated results ({totalParties}{" "}
            {totalParties === 1 ? "party" : "parties"}). Page totals are never
            substituted for filtered report totals.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <label
            htmlFor="aging-page-size"
            className="text-xs text-muted-foreground"
          >
            Rows per page
          </label>
          <Select
            id="aging-page-size"
            value={String(limit)}
            onChange={(e) => onPageSizeChange(Number(e.target.value))}
            className="min-h-[44px] w-24 sm:h-8 sm:min-h-0"
          >
            {PAGE_SIZE_OPTIONS.map((size) => (
              <option key={size} value={size}>
                {size}
              </option>
            ))}
          </Select>
        </div>
      </CardHeader>
      <CardContent className="space-y-4 p-0 sm:p-4 sm:pt-0">
        {isLoading ? (
          <div className="space-y-2 p-4 sm:p-0">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
          </div>
        ) : items.length === 0 ? (
          <div className="p-4 sm:p-0">
            <EmptyState
              title={`No ${partyLabel.toLowerCase()} aging balances`}
              description="No open documents or unapplied advances match the selected as-of date and filters."
            />
          </div>
        ) : (
          <>
            {/* Desktop table with sticky header and horizontal scroll safety */}
            <div className="hidden overflow-x-auto rounded-md border border-border sm:block">
              <table className="w-full min-w-[960px] border-collapse text-sm">
                <thead className="sticky top-0 z-10 bg-surface-subtle text-xs font-medium text-muted-foreground">
                  <tr className="border-b border-border">
                    <th className="px-3 py-2.5 text-left">{partyLabel}</th>
                    <th className="px-3 py-2.5 text-right">Current</th>
                    <th className="px-3 py-2.5 text-right">1–30d</th>
                    <th className="px-3 py-2.5 text-right">31–60d</th>
                    <th className="px-3 py-2.5 text-right">61–90d</th>
                    <th className="px-3 py-2.5 text-right">91+d</th>
                    <th className="px-3 py-2.5 text-right">Total Open</th>
                    <th className="px-3 py-2.5 text-right">Advances</th>
                    <th className="px-3 py-2.5 text-center">Docs</th>
                    <th className="px-3 py-2.5 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border bg-surface">
                  {items.map((row) => {
                    const isAdvanceOnly =
                      row.document_count === 0 &&
                      isNonZeroMoneyString(row.unapplied_advance);
                    return (
                      <tr
                        key={row.party_id}
                        className="transition-colors hover:bg-surface-subtle/60"
                      >
                        <td className="px-3 py-2.5">
                          <div className="flex flex-col gap-0.5">
                            <span className="font-medium text-foreground">
                              {row.party_name}
                            </span>
                            <div className="flex flex-wrap items-center gap-1.5">
                              {row.party_code ? (
                                <span className="font-mono text-xs text-muted-foreground">
                                  {row.party_code}
                                </span>
                              ) : null}
                              {isAdvanceOnly ? (
                                <Badge variant="teal">Advance only</Badge>
                              ) : null}
                              {row.unclassified_count > 0 ? (
                                <Badge variant="secondary">
                                  {row.unclassified_count} no due date
                                </Badge>
                              ) : null}
                              {row.negative_balance_count > 0 ? (
                                <Badge variant="danger">
                                  {row.negative_balance_count} negative
                                </Badge>
                              ) : null}
                            </div>
                          </div>
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono tabular-nums">
                          {formatAgingMoney(row.current_amount, row.currency)}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono tabular-nums">
                          {formatAgingMoney(
                            row.bucket_1_30_amount,
                            row.currency
                          )}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono tabular-nums">
                          {formatAgingMoney(
                            row.bucket_31_60_amount,
                            row.currency
                          )}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono tabular-nums">
                          {formatAgingMoney(
                            row.bucket_61_90_amount,
                            row.currency
                          )}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono tabular-nums">
                          {formatAgingMoney(
                            row.bucket_91_plus_amount,
                            row.currency
                          )}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono font-semibold tabular-nums">
                          {formatAgingMoney(
                            row.total_outstanding,
                            row.currency
                          )}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono tabular-nums">
                          {formatAgingMoney(
                            row.unapplied_advance,
                            row.currency
                          )}
                        </td>
                        <td className="px-3 py-2.5 text-center font-mono tabular-nums">
                          {row.document_count}
                        </td>
                        <td className="px-3 py-2.5 text-right">
                          <Button
                            type="button"
                            size="sm"
                            variant="secondary"
                            onClick={() => onSelectParty(row)}
                          >
                            <Eye
                              className="mr-1.5 h-3.5 w-3.5"
                              aria-hidden="true"
                            />
                            View details
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
                {totals ? (
                  <tfoot className="border-t-2 border-border-strong bg-surface-subtle font-medium">
                    <tr>
                      <td className="px-3 py-2.5 text-xs uppercase tracking-wide text-muted-foreground">
                        Filtered Total (all {totalParties}{" "}
                        {totalParties === 1 ? "party" : "parties"})
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums">
                        {formatAgingMoney(
                          totals.current_amount,
                          displayCurrency
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums">
                        {formatAgingMoney(
                          totals.bucket_1_30_amount,
                          displayCurrency
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums">
                        {formatAgingMoney(
                          totals.bucket_31_60_amount,
                          displayCurrency
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums">
                        {formatAgingMoney(
                          totals.bucket_61_90_amount,
                          displayCurrency
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums">
                        {formatAgingMoney(
                          totals.bucket_91_plus_amount,
                          displayCurrency
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono font-semibold tabular-nums">
                        {formatAgingMoney(
                          totals.total_outstanding,
                          displayCurrency
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums">
                        {formatAgingMoney(
                          totals.unapplied_advance,
                          displayCurrency
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-center font-mono tabular-nums">
                        {totals.document_count}
                      </td>
                      <td />
                    </tr>
                  </tfoot>
                ) : null}
              </table>
            </div>

            {/* Mobile stacked cards with 44px touch targets */}
            <div className="space-y-3 px-4 sm:hidden">
              {items.map((row) => {
                const isAdvanceOnly =
                  row.document_count === 0 &&
                  isNonZeroMoneyString(row.unapplied_advance);
                return (
                  <div
                    key={row.party_id}
                    className="space-y-3 rounded-lg border border-border bg-surface p-3.5"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 space-y-1">
                        <p className="truncate font-medium text-foreground">
                          {row.party_name}
                        </p>
                        <div className="flex flex-wrap gap-1.5">
                          {row.party_code ? (
                            <span className="font-mono text-xs text-muted-foreground">
                              {row.party_code}
                            </span>
                          ) : null}
                          {isAdvanceOnly ? (
                            <Badge variant="teal">Advance only</Badge>
                          ) : null}
                          {row.unclassified_count > 0 ? (
                            <Badge variant="secondary">
                              {row.unclassified_count} no due date
                            </Badge>
                          ) : null}
                          {row.negative_balance_count > 0 ? (
                            <Badge variant="danger">
                              {row.negative_balance_count} negative
                            </Badge>
                          ) : null}
                        </div>
                      </div>
                      <span className="shrink-0 font-mono text-sm font-semibold tabular-nums">
                        {formatAgingMoney(row.total_outstanding, row.currency)}
                      </span>
                    </div>
                    <dl className="space-y-1.5 text-xs">
                      <div className="flex items-center justify-between gap-3">
                        <dt className="text-muted-foreground">Current</dt>
                        <dd className="whitespace-nowrap font-mono tabular-nums">
                          {formatAgingMoney(row.current_amount, row.currency)}
                        </dd>
                      </div>
                      <div className="flex items-center justify-between gap-3">
                        <dt className="text-muted-foreground">1–30d</dt>
                        <dd className="whitespace-nowrap font-mono tabular-nums">
                          {formatAgingMoney(
                            row.bucket_1_30_amount,
                            row.currency
                          )}
                        </dd>
                      </div>
                      <div className="flex items-center justify-between gap-3">
                        <dt className="text-muted-foreground">31–60d</dt>
                        <dd className="whitespace-nowrap font-mono tabular-nums">
                          {formatAgingMoney(
                            row.bucket_31_60_amount,
                            row.currency
                          )}
                        </dd>
                      </div>
                      <div className="flex items-center justify-between gap-3">
                        <dt className="text-muted-foreground">61–90d</dt>
                        <dd className="whitespace-nowrap font-mono tabular-nums">
                          {formatAgingMoney(
                            row.bucket_61_90_amount,
                            row.currency
                          )}
                        </dd>
                      </div>
                      <div className="flex items-center justify-between gap-3">
                        <dt className="text-muted-foreground">91+d</dt>
                        <dd className="whitespace-nowrap font-mono tabular-nums">
                          {formatAgingMoney(
                            row.bucket_91_plus_amount,
                            row.currency
                          )}
                        </dd>
                      </div>
                      <div className="flex items-center justify-between gap-3">
                        <dt className="text-muted-foreground">Advances</dt>
                        <dd className="whitespace-nowrap font-mono tabular-nums">
                          {formatAgingMoney(
                            row.unapplied_advance,
                            row.currency
                          )}
                        </dd>
                      </div>
                    </dl>
                    <Button
                      type="button"
                      size="sm"
                      variant="secondary"
                      className="min-h-[44px] w-full"
                      onClick={() => onSelectParty(row)}
                    >
                      <Eye className="mr-1.5 h-4 w-4" aria-hidden="true" />
                      View details ({row.document_count})
                    </Button>
                  </div>
                );
              })}
              {totals ? (
                <div className="space-y-1.5 rounded-lg border border-border-strong bg-surface-subtle p-3.5 text-xs">
                  <p className="font-semibold uppercase tracking-wide text-muted-foreground">
                    Filtered Total (all {totalParties}{" "}
                    {totalParties === 1 ? "party" : "parties"})
                  </p>
                  <div className="flex justify-between font-mono text-sm font-semibold tabular-nums">
                    <span>Total Open</span>
                    <span>
                      {formatAgingMoney(
                        totals.total_outstanding,
                        displayCurrency
                      )}
                    </span>
                  </div>
                  <div className="flex justify-between font-mono tabular-nums">
                    <span className="text-muted-foreground">Advances</span>
                    <span>
                      {formatAgingMoney(
                        totals.unapplied_advance,
                        displayCurrency
                      )}
                    </span>
                  </div>
                </div>
              ) : null}
            </div>

            <div className="px-4 pb-4 sm:p-0">
              <Pagination
                offset={offset}
                limit={limit}
                total={totalParties}
                visibleCount={items.length}
                onOffsetChange={onPageChange}
              />
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}
