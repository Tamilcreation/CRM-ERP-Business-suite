"use client";

import { AlertTriangle, CheckCircle2, Info } from "lucide-react";

import {
  formatAgingMoney,
  isNonZeroMoneyString,
} from "@/components/finance/aging-helpers";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import type {
  AgingDomain,
  AgingReconciliationBridgeRead,
  AgingTotalsRead,
} from "@/types/aging";

export interface AgingReconciliationPanelProps {
  domain: AgingDomain;
  currency: string | undefined;
  reconciliation: AgingReconciliationBridgeRead | null | undefined;
  totals: AgingTotalsRead | undefined;
  isFiltered: boolean;
  isLoading: boolean;
  isError: boolean;
  onClearFilters?: () => void;
}

export function AgingReconciliationPanel({
  domain,
  currency,
  reconciliation,
  totals,
  isFiltered,
  isLoading,
  isError,
  onClearFilters,
}: AgingReconciliationPanelProps) {
  if (isLoading) {
    return <Skeleton className="h-48 w-full rounded-lg" />;
  }

  if (isError) {
    return null;
  }

  const displayCurrency = totals?.currency ?? currency;

  if (reconciliation === null || (isFiltered && !reconciliation)) {
    return (
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">
            GL Control & Advances Reconciliation
          </CardTitle>
        </CardHeader>
        <CardContent className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-sm text-muted-foreground">
            <Info className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>Clear filters to view full reconciliation.</span>
          </div>
          {onClearFilters ? (
            <Button
              type="button"
              size="sm"
              variant="secondary"
              className="min-h-[44px] sm:min-h-0"
              onClick={onClearFilters}
            >
              Clear filters
            </Button>
          ) : null}
        </CardContent>
      </Card>
    );
  }

  if (!reconciliation) {
    return null;
  }

  const hasAdvanceAccount = Boolean(reconciliation.advance_account_id);
  const controlOk = reconciliation.is_reconciled;
  const advanceOk = hasAdvanceAccount ? reconciliation.advance_is_reconciled : true;
  const hasManual = reconciliation.has_manual_gl_activity;
  const hasOrphanNotes = isNonZeroMoneyString(
    reconciliation.orphan_notes_adjustment
  );
  const hasNegative = Boolean(totals && totals.negative_balance_count > 0);
  const hasUnclassified = Boolean(totals && totals.unclassified_count > 0);

  // Never show an all-clear badge if ANY check has a mismatch, manual entry, or anomaly.
  const allClean =
    controlOk && advanceOk && !hasManual && !hasNegative && !hasUnclassified;

  const domainLabel = domain === "ar" ? "AR Control" : "AP Control";
  const advanceLabel =
    domain === "ar" ? "Customer Advances" : "Supplier Advances";

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <CardTitle className="text-base">
              GL Control & Advances Reconciliation
            </CardTitle>
            <CardDescription>
              Each control bridge and exception check is evaluated independently.
              Zero control variance never suppresses an advance mismatch, manual
              GL entry, or document anomaly.
            </CardDescription>
          </div>
          {allClean ? (
            <Badge variant="success">
              <span className="inline-flex items-center gap-1">
                <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                All checks reconciled
              </span>
            </Badge>
          ) : (
            <Badge variant={controlOk && advanceOk ? "warning" : "danger"}>
              <span className="inline-flex items-center gap-1">
                <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                Attention required
              </span>
            </Badge>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-4 lg:grid-cols-2">
          {/* Control account bridge */}
          <div className="space-y-2.5 rounded-lg border border-border bg-surface p-3.5 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="font-medium text-foreground">
                  {domainLabel} ({reconciliation.control_account_code})
                </p>
                <p className="text-xs text-muted-foreground">
                  {reconciliation.control_account_name}
                </p>
              </div>
              <Badge variant={controlOk ? "success" : "danger"}>
                {controlOk ? "Reconciled (0.00)" : "Variance detected"}
              </Badge>
            </div>
            <dl className="space-y-1.5 text-xs">
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">Aging Subledger Total</dt>
                <dd className="font-mono tabular-nums">
                  {formatAgingMoney(
                    reconciliation.aging_subledger_total,
                    displayCurrency
                  )}
                </dd>
              </div>
              {hasOrphanNotes ? (
                <div className="flex justify-between gap-3 text-warning">
                  <dt>Orphan Notes Adjustment</dt>
                  <dd className="font-mono tabular-nums">
                    {formatAgingMoney(
                      reconciliation.orphan_notes_adjustment,
                      displayCurrency
                    )}
                  </dd>
                </div>
              ) : null}
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">Full Subledger Total</dt>
                <dd className="font-mono tabular-nums">
                  {formatAgingMoney(
                    reconciliation.full_subledger_total,
                    displayCurrency
                  )}
                </dd>
              </div>
              <div className="flex justify-between gap-3 border-t border-border pt-1.5">
                <dt className="text-muted-foreground">
                  GL Module Posted ({domain.toUpperCase()})
                </dt>
                <dd className="font-mono tabular-nums">
                  {formatAgingMoney(
                    reconciliation.gl_module_posted,
                    displayCurrency
                  )}
                </dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">
                  GL Payments Module Posted
                </dt>
                <dd className="font-mono tabular-nums">
                  {formatAgingMoney(
                    reconciliation.gl_payments_module_posted,
                    displayCurrency
                  )}
                </dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt
                  className={
                    isNonZeroMoneyString(reconciliation.gl_manual_or_other)
                      ? "font-medium text-warning"
                      : "text-muted-foreground"
                  }
                >
                  Manual / Other GL Activity
                </dt>
                <dd
                  className={`font-mono tabular-nums ${
                    isNonZeroMoneyString(reconciliation.gl_manual_or_other)
                      ? "font-medium text-warning"
                      : ""
                  }`}
                >
                  {formatAgingMoney(
                    reconciliation.gl_manual_or_other,
                    displayCurrency
                  )}
                </dd>
              </div>
              <div className="flex justify-between gap-3 border-t border-border pt-1.5 font-medium">
                <dt>GL Control Balance</dt>
                <dd className="font-mono tabular-nums">
                  {formatAgingMoney(
                    reconciliation.gl_control_balance,
                    displayCurrency
                  )}
                </dd>
              </div>
              <div className="flex justify-between gap-3 font-semibold">
                <dt>Control Variance</dt>
                <dd
                  className={`font-mono tabular-nums ${
                    controlOk ? "text-success" : "text-danger"
                  }`}
                >
                  {formatAgingMoney(reconciliation.variance, displayCurrency)}
                </dd>
              </div>
            </dl>
          </div>

          {/* Advances account bridge */}
          <div className="space-y-2.5 rounded-lg border border-border bg-surface p-3.5 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="font-medium text-foreground">
                  {advanceLabel}
                  {reconciliation.advance_account_code
                    ? ` (${reconciliation.advance_account_code})`
                    : ""}
                </p>
                <p className="text-xs text-muted-foreground">
                  {reconciliation.advance_account_name ??
                    "No advance account mapped for this organization"}
                </p>
              </div>
              {hasAdvanceAccount ? (
                <Badge variant={advanceOk ? "success" : "danger"}>
                  {advanceOk ? "Reconciled (0.00)" : "Variance detected"}
                </Badge>
              ) : (
                <Badge variant="secondary">Not mapped</Badge>
              )}
            </div>
            <dl className="space-y-1.5 text-xs">
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">
                  Advance Subledger Total
                </dt>
                <dd className="font-mono tabular-nums">
                  {formatAgingMoney(
                    reconciliation.advance_subledger_total,
                    displayCurrency
                  )}
                </dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">
                  Payments Module Posted
                </dt>
                <dd className="font-mono tabular-nums">
                  {formatAgingMoney(
                    reconciliation.advance_gl_payments_module_posted,
                    displayCurrency
                  )}
                </dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt
                  className={
                    isNonZeroMoneyString(
                      reconciliation.advance_gl_manual_or_other
                    )
                      ? "font-medium text-warning"
                      : "text-muted-foreground"
                  }
                >
                  Manual / Other GL Activity
                </dt>
                <dd
                  className={`font-mono tabular-nums ${
                    isNonZeroMoneyString(
                      reconciliation.advance_gl_manual_or_other
                    )
                      ? "font-medium text-warning"
                      : ""
                  }`}
                >
                  {formatAgingMoney(
                    reconciliation.advance_gl_manual_or_other,
                    displayCurrency
                  )}
                </dd>
              </div>
              <div className="flex justify-between gap-3 border-t border-border pt-1.5 font-medium">
                <dt>Advance GL Balance</dt>
                <dd className="font-mono tabular-nums">
                  {formatAgingMoney(
                    reconciliation.advance_gl_balance,
                    displayCurrency
                  )}
                </dd>
              </div>
              <div className="flex justify-between gap-3 font-semibold">
                <dt>Advance Variance</dt>
                <dd
                  className={`font-mono tabular-nums ${
                    advanceOk ? "text-success" : "text-danger"
                  }`}
                >
                  {formatAgingMoney(
                    reconciliation.advance_variance,
                    displayCurrency
                  )}
                </dd>
              </div>
            </dl>
          </div>
        </div>

        {(hasManual || hasNegative || hasUnclassified) && (
          <div className="space-y-2">
            {hasManual ? (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-md border border-warning/30 bg-warning-subtle px-3 py-2 text-xs text-warning"
              >
                <AlertTriangle
                  className="mt-0.5 h-3.5 w-3.5 shrink-0"
                  aria-hidden="true"
                />
                <span>
                  Manual or non-module GL activity is present on control or
                  advance accounts. Review manual journals when investigating
                  variances.
                </span>
              </div>
            ) : null}
            {hasNegative && totals ? (
              <div
                role="status"
                className="flex items-start gap-2 rounded-md border border-danger/30 bg-danger-subtle px-3 py-2 text-xs text-danger"
              >
                <AlertTriangle
                  className="mt-0.5 h-3.5 w-3.5 shrink-0"
                  aria-hidden="true"
                />
                <span>
                  {totals.negative_balance_count} document(s) have a negative
                  open balance totaling{" "}
                  {formatAgingMoney(
                    totals.negative_balance_amount,
                    displayCurrency
                  )}
                  .
                </span>
              </div>
            ) : null}
            {hasUnclassified && totals ? (
              <div
                role="status"
                className="flex items-start gap-2 rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs text-foreground"
              >
                <Info
                  className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground"
                  aria-hidden="true"
                />
                <span>
                  {totals.unclassified_count} open document(s) are missing a due
                  date, totaling{" "}
                  {formatAgingMoney(
                    totals.unclassified_amount,
                    displayCurrency
                  )}
                  .
                </span>
              </div>
            ) : null}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
