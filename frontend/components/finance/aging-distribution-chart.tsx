"use client";

import {
  AGING_BUCKET_META,
  AGING_POSITIVE_BUCKETS,
  computePositiveSharePercent,
  formatAgingMoney,
  getBucketAmountFromTotals,
  parseSignedMoneyToCents,
} from "@/components/finance/aging-helpers";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import type { AgingBucket, AgingTotalsRead } from "@/types/aging";

export interface AgingDistributionChartProps {
  totals: AgingTotalsRead | undefined;
  currency: string | undefined;
  activeBucket: AgingBucket | undefined;
  onSelectBucket: (bucket: AgingBucket | undefined) => void;
  isLoading: boolean;
  isError: boolean;
}

export function AgingDistributionChart({
  totals,
  currency,
  activeBucket,
  onSelectBucket,
  isLoading,
  isError,
}: AgingDistributionChartProps) {
  if (isLoading) {
    return <Skeleton className="h-60 w-full rounded-lg" />;
  }

  if (isError || !totals) {
    return null;
  }

  const displayCurrency = totals.currency || currency;
  const totalPositiveCents = AGING_POSITIVE_BUCKETS.reduce((acc, b) => {
    const cents = parseSignedMoneyToCents(getBucketAmountFromTotals(totals, b));
    return cents !== null && cents > BigInt(0) ? acc + cents : acc;
  }, BigInt(0));

  function handleToggle(bucket: AgingBucket) {
    onSelectBucket(activeBucket === bucket ? undefined : bucket);
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="text-base">Aging Bucket Distribution</CardTitle>
            <CardDescription>
              Select any bucket to filter the table and drilldown. Unapplied
              advances are reported separately and excluded from aging buckets.
            </CardDescription>
          </div>
          {activeBucket ? (
            <button
              type="button"
              onClick={() => onSelectBucket(undefined)}
              className="min-h-[44px] rounded-md border border-border px-3 text-xs font-medium text-muted-foreground hover:bg-surface-subtle hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:min-h-[32px]"
            >
              Clear bucket filter
            </button>
          ) : null}
        </div>
      </CardHeader>
      <CardContent className="relative space-y-3 overflow-hidden">
        <div
          role="group"
          aria-label="Filter by aging bucket"
          className="space-y-2"
        >
          {AGING_POSITIVE_BUCKETS.map((bucket) => {
            const meta = AGING_BUCKET_META[bucket];
            const rawAmount = getBucketAmountFromTotals(totals, bucket);
            const share = computePositiveSharePercent(
              rawAmount,
              totalPositiveCents
            );
            const selected = activeBucket === bucket;
            return (
              <button
                key={bucket}
                type="button"
                aria-pressed={selected}
                onClick={() => handleToggle(bucket)}
                className={cn(
                  "flex min-h-[44px] w-full flex-col gap-1.5 rounded-md border px-3 py-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  selected
                    ? "border-primary bg-primary/5"
                    : "border-border bg-surface hover:bg-surface-subtle"
                )}
              >
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <span className="font-medium text-foreground">
                    {meta.label}
                  </span>
                  <span className="flex items-center gap-2 font-mono tabular-nums">
                    <span className="text-muted-foreground">
                      {share.toFixed(1)}%
                    </span>
                    <span className="font-semibold text-foreground">
                      {formatAgingMoney(rawAmount, displayCurrency)}
                    </span>
                  </span>
                </div>
                <div
                  aria-hidden="true"
                  className="h-2.5 w-full overflow-hidden rounded-full bg-surface-subtle"
                >
                  <div
                    className={cn(
                      "h-full rounded-full transition-[width] duration-200",
                      meta.barClass
                    )}
                    style={{ width: `${Math.min(100, Math.max(0, share))}%` }}
                  />
                </div>
              </button>
            );
          })}
        </div>

        {(totals.unclassified_count > 0 ||
          totals.negative_balance_count > 0 ||
          activeBucket === "unclassified" ||
          activeBucket === "negative_balance") && (
          <div className="flex flex-wrap gap-2 border-t border-border pt-3">
            {(totals.unclassified_count > 0 ||
              activeBucket === "unclassified") && (
              <button
                type="button"
                aria-pressed={activeBucket === "unclassified"}
                onClick={() => handleToggle("unclassified")}
                className={cn(
                  "inline-flex min-h-[44px] items-center gap-2 rounded-md border px-3 py-1.5 text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:min-h-[34px]",
                  activeBucket === "unclassified"
                    ? "border-primary bg-primary/5"
                    : "border-border bg-surface hover:bg-surface-subtle"
                )}
              >
                <Badge variant="secondary">Unclassified</Badge>
                <span className="font-mono tabular-nums text-foreground">
                  {formatAgingMoney(totals.unclassified_amount, displayCurrency)}
                </span>
                <span className="text-muted-foreground">
                  ({totals.unclassified_count})
                </span>
              </button>
            )}
            {(totals.negative_balance_count > 0 ||
              activeBucket === "negative_balance") && (
              <button
                type="button"
                aria-pressed={activeBucket === "negative_balance"}
                onClick={() => handleToggle("negative_balance")}
                className={cn(
                  "inline-flex min-h-[44px] items-center gap-2 rounded-md border px-3 py-1.5 text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:min-h-[34px]",
                  activeBucket === "negative_balance"
                    ? "border-primary bg-primary/5"
                    : "border-danger/40 bg-danger-subtle/50 hover:bg-danger-subtle"
                )}
              >
                <Badge variant="danger">Negative Balance</Badge>
                <span className="font-mono tabular-nums text-foreground">
                  {formatAgingMoney(
                    totals.negative_balance_amount,
                    displayCurrency
                  )}
                </span>
                <span className="text-muted-foreground">
                  ({totals.negative_balance_count})
                </span>
              </button>
            )}
          </div>
        )}

        <table className="sr-only">
          <caption>Aging bucket totals in {displayCurrency}</caption>
          <thead>
            <tr>
              <th>Bucket</th>
              <th>Amount</th>
              <th>Share of positive buckets</th>
            </tr>
          </thead>
          <tbody>
            {AGING_POSITIVE_BUCKETS.map((bucket) => {
              const rawAmount = getBucketAmountFromTotals(totals, bucket);
              return (
                <tr key={bucket}>
                  <td>{AGING_BUCKET_META[bucket].label}</td>
                  <td>{formatAgingMoney(rawAmount, displayCurrency)}</td>
                  <td>
                    {computePositiveSharePercent(
                      rawAmount,
                      totalPositiveCents
                    ).toFixed(1)}
                    %
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </CardContent>
    </Card>
  );
}
