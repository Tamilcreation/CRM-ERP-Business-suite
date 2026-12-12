import { cn } from "@/lib/utils";
import type { DealColumn } from "@/services/deals";

const STAGE_BAR_COLORS: Record<string, string> = {
  slate: "bg-muted-foreground",
  sky: "bg-teal",
  indigo: "bg-primary",
  violet: "bg-primary",
  teal: "bg-teal",
  amber: "bg-warning",
  emerald: "bg-success",
  green: "bg-success",
  rose: "bg-destructive",
  red: "bg-destructive",
};

export function parseDecimalToCents(raw: string): bigint {
  const cleaned = raw.trim();
  if (!cleaned) return 0n;
  const negative = cleaned.startsWith("-");
  const unsigned = negative ? cleaned.slice(1) : cleaned;
  const [wholePart = "0", fracPart = ""] = unsigned.split(".");
  const wholeDigits = wholePart.replace(/[^0-9]/g, "") || "0";
  const fracDigits = fracPart.replace(/[^0-9]/g, "").padEnd(2, "0").slice(0, 2);
  const cents = BigInt(wholeDigits) * 100n + BigInt(fracDigits);
  return negative ? -cents : cents;
}

export function formatCurrencyCents(currency: string, cents: bigint): string {
  const negative = cents < 0n;
  const abs = negative ? -cents : cents;
  const whole = (abs / 100n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const frac = (abs % 100n).toString().padStart(2, "0");
  return `${currency} ${negative ? "-" : ""}${whole}.${frac}`;
}

export function getStageColorBarClass(color?: string, isClosed?: boolean, isWon?: boolean): string {
  if (color) {
    const key = color.trim().toLowerCase();
    if (STAGE_BAR_COLORS[key]) return STAGE_BAR_COLORS[key];
  }
  if (isClosed) return isWon ? "bg-success" : "bg-destructive";
  return "bg-primary";
}

export function DealAnalyticsStrip({ columns }: { columns: DealColumn[] }) {
  if (columns.length === 0) return null;

  let totalDeals = 0;
  let openDeals = 0;
  let wonDeals = 0;
  let lostDeals = 0;
  const currencyTotals = new Map<string, bigint>();

  for (const column of columns) {
    const count = column.total_count ?? 0;
    totalDeals += count;
    if (column.stage.is_closed) {
      if (column.stage.is_won) wonDeals += count;
      else lostDeals += count;
    } else {
      openDeals += count;
    }
    for (const entry of column.totals_by_currency ?? []) {
      const code = entry.currency.toUpperCase();
      const prev = currencyTotals.get(code) ?? 0n;
      currencyTotals.set(code, prev + parseDecimalToCents(entry.total_amount));
    }
  }

  const currencies = Array.from(currencyTotals.entries());

  return (
    <section
      aria-label="Board summary visible to you"
      className="space-y-3 rounded-lg border border-border bg-card p-4 shadow-card"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="space-y-0.5">
          <h2 className="type-card-title">Pipeline summary (visible to you)</h2>
          <p className="type-supporting">
            Totals reflect loaded stage summaries visible to you grouped by currency.
          </p>
        </div>
        <span className="type-supporting tabular-nums">
          {openDeals} open · {wonDeals} won · {lostDeals} lost
        </span>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-md border border-border bg-surface-subtle px-3.5 py-2.5">
          <p className="type-supporting">Deals visible to you</p>
          <p className="type-kpi mt-1">{totalDeals}</p>
        </div>

        {currencies.length === 0 ? (
          <div className="rounded-md border border-border bg-surface-subtle px-3.5 py-2.5">
            <p className="type-supporting">Pipeline value (visible to you)</p>
            <p className="type-kpi mt-1 text-muted-foreground">—</p>
          </div>
        ) : (
          currencies.map(([currency, cents]) => (
            <div
              key={currency}
              className="rounded-md border border-border bg-surface-subtle px-3.5 py-2.5"
            >
              <p className="type-supporting">{currency} visible to you</p>
              <p className="type-kpi mt-1">{formatCurrencyCents(currency, cents)}</p>
            </div>
          ))
        )}
      </div>

      {totalDeals > 0 ? (
        <div className="space-y-2 pt-0.5">
          <div
            className="flex h-2 w-full overflow-hidden rounded-full bg-surface-subtle"
            role="img"
            aria-label="Deal count distribution across visible stages"
          >
            {columns.map((column) => {
              if (column.total_count <= 0) return null;
              const pct = (column.total_count / totalDeals) * 100;
              return (
                <div
                  key={column.stage.id}
                  style={{ width: `${pct}%` }}
                  className={cn(
                    "h-full border-r border-card last:border-r-0",
                    getStageColorBarClass(
                      column.stage.color,
                      column.stage.is_closed,
                      column.stage.is_won
                    )
                  )}
                  title={`${column.stage.name}: ${column.total_count}`}
                />
              );
            })}
          </div>
          <div className="flex flex-wrap gap-x-4 gap-y-1">
            {columns.map((column) => (
              <span key={column.stage.id} className="inline-flex items-center gap-1.5 text-xs text-muted-foreground tabular-nums">
                <span
                  aria-hidden="true"
                  className={cn(
                    "h-2 w-2 rounded-full",
                    getStageColorBarClass(
                      column.stage.color,
                      column.stage.is_closed,
                      column.stage.is_won
                    )
                  )}
                />
                <span>{column.stage.name}:</span>
                <span className="font-medium text-foreground">{column.total_count}</span>
              </span>
            ))}
          </div>
        </div>
      ) : null}
    </section>
  );
}
