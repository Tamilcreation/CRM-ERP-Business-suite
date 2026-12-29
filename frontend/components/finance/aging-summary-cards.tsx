"use client";

import { AlertTriangle } from "lucide-react";

import {
  computeTotalOverdueExact,
  formatAgingMoney,
} from "@/components/finance/aging-helpers";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import type { AgingDomain, AgingTotalsRead } from "@/types/aging";

export interface AgingSummaryCardsProps {
  domain: AgingDomain;
  totals: AgingTotalsRead | undefined;
  currency: string | undefined;
  isLoading: boolean;
  isError: boolean;
  isFiltered: boolean;
}

export function AgingSummaryCards({
  domain,
  totals,
  currency,
  isLoading,
  isError,
  isFiltered,
}: AgingSummaryCardsProps) {
  if (isLoading) {
    return (
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }).map((_, i) => (
          <Skeleton key={i} className="h-28 w-full rounded-lg" />
        ))}
      </div>
    );
  }

  const displayCurrency = totals?.currency ?? currency;
  const totalOverdue =
    !isError && totals ? computeTotalOverdueExact(totals) : null;

  const openLabel =
    domain === "ar" ? "Total Open Receivables" : "Total Open Payables";
  const advanceLabel =
    domain === "ar"
      ? "Unapplied Customer Advances"
      : "Unapplied Supplier Advances";
  const advanceCaption =
    domain === "ar"
      ? "Separate liability (2410) — excluded from overdue"
      : "Separate asset (1410) — excluded from overdue";

  const cards = [
    {
      label: openLabel,
      value:
        !isError && totals
          ? formatAgingMoney(totals.total_outstanding, displayCurrency)
          : "Unavailable",
      caption:
        !isError && totals
          ? `${totals.document_count} open ${
              domain === "ar" ? "invoice" : "bill"
            }${totals.document_count === 1 ? "" : "s"}${
              isFiltered ? " (filtered)" : ""
            }`
          : "Unable to load authoritative total",
      tone: "text-foreground",
    },
    {
      label: "Current (Not Due)",
      value:
        !isError && totals
          ? formatAgingMoney(totals.current_amount, displayCurrency)
          : "Unavailable",
      caption: "Due on or after as-of date",
      tone: "text-foreground",
    },
    {
      label: "Total Overdue",
      value:
        !isError && totalOverdue !== null
          ? formatAgingMoney(totalOverdue, displayCurrency)
          : "Unavailable",
      caption: "Sum of 1–30, 31–60, 61–90 & 91+ days",
      tone:
        !isError && totalOverdue !== null && totalOverdue !== "0.00"
          ? "text-danger"
          : "text-foreground",
    },
    {
      label: advanceLabel,
      value:
        !isError && totals
          ? formatAgingMoney(totals.unapplied_advance, displayCurrency)
          : "Unavailable",
      caption: advanceCaption,
      tone: "text-foreground",
    },
  ];

  const hasAnomalies = Boolean(
    !isError &&
      totals &&
      (totals.unclassified_count > 0 || totals.negative_balance_count > 0)
  );

  return (
    <div className="space-y-2">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {cards.map((card) => (
          <Card key={card.label}>
            <CardContent className="space-y-1.5 p-4">
              <p className="text-xs font-medium text-muted-foreground">
                {card.label}
              </p>
              <p
                className={`font-mono text-xl font-semibold tabular-nums tracking-tight ${card.tone}`}
              >
                {card.value}
              </p>
              <p className="text-xs text-muted-foreground">{card.caption}</p>
            </CardContent>
          </Card>
        ))}
      </div>
      {hasAnomalies && totals ? (
        <div
          role="status"
          className="flex flex-wrap items-center gap-2 rounded-md border border-warning/30 bg-warning-subtle px-3 py-2 text-xs text-warning"
        >
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>
            Exceptions included in open total:
            {totals.unclassified_count > 0
              ? ` ${totals.unclassified_count} unclassified (missing due date, ${formatAgingMoney(totals.unclassified_amount, displayCurrency)})`
              : ""}
            {totals.unclassified_count > 0 && totals.negative_balance_count > 0
              ? " ·"
              : ""}
            {totals.negative_balance_count > 0
              ? ` ${totals.negative_balance_count} negative balance (${formatAgingMoney(totals.negative_balance_amount, displayCurrency)})`
              : ""}
            .
          </span>
        </div>
      ) : null}
    </div>
  );
}
