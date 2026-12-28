"use client";

import { AlertTriangle, CheckCircle2 } from "lucide-react";
import { useState } from "react";

import { PaymentsCaNotice, RECEIPTS_PERMS } from "@/components/finance/payments-helpers";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAllCrmAccounts } from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import {
  useCustomerAdvancesReconciliation,
  useCustomerOutstanding,
} from "@/hooks/use-payments";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export function CustomerAdvancesPanel() {
  const { hasPermission } = useAuth();
  const canRead = hasPermission("finance:reconciliation:read");
  const [asOfDate, setAsOfDate] = useState(todayIso());
  const query = useCustomerAdvancesReconciliation(asOfDate, canRead);
  const data = query.data;

  if (!canRead) return null;

  return (
    <Card>
      <CardHeader className="flex flex-col gap-4 sm:flex-row sm:flex-wrap sm:items-end sm:justify-between">
        <div className="space-y-1">
          <CardTitle>Customer Advances Reconciliation (2410)</CardTitle>
          <CardDescription>
            Reconciles immutable payment events (P + R − (A + U)) against the GL Customer Advances
            control account (credit − debit).
          </CardDescription>
        </div>
        <div className="space-y-1">
          <Label htmlFor="advReconAsOf">As-of Date</Label>
          <Input
            id="advReconAsOf"
            type="date"
            value={asOfDate}
            onChange={(e) => setAsOfDate(e.target.value)}
            className="min-h-[44px] sm:min-h-0"
          />
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <PaymentsCaNotice />
        {query.isLoading ? (
          <Skeleton className="h-36 w-full" />
        ) : query.isError || !data ? (
          <ErrorState
            message="Customer Advances reconciliation is unavailable. Unavailable values are never displayed as zero."
            onRetry={() => void query.refetch()}
          />
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface px-4 py-3">
              <div>
                <p className="text-sm font-medium">
                  Account: <span className="font-mono">{data.advance_account_code}</span>
                </p>
                <p className="text-xs text-muted-foreground">
                  As of {data.as_of_date} ({data.currency})
                </p>
              </div>
              <Badge variant={data.is_reconciled ? "success" : "danger"}>
                {data.is_reconciled ? (
                  <span className="flex items-center gap-1">
                    <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" /> Reconciled (0.00)
                  </span>
                ) : (
                  <span className="flex items-center gap-1">
                    <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" /> Variance
                  </span>
                )}
              </Badge>
            </div>
            <div className="grid gap-4 md:grid-cols-2">
              <div className="space-y-2 rounded-lg border border-border p-3 text-sm">
                <p className="font-medium">Subledger Events</p>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Gross effective receipts (P+R)</span>
                  <span className="font-mono tabular-nums">
                    {data.currency} {data.gross_effective_receipts}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Net applied allocations (−)</span>
                  <span className="font-mono tabular-nums">
                    {data.currency} {data.net_applied_allocations}
                  </span>
                </div>
                <div className="flex justify-between border-t border-border pt-2 font-semibold">
                  <span>Subledger advance balance</span>
                  <span className="font-mono tabular-nums">
                    {data.currency} {data.subledger_advance_balance}
                  </span>
                </div>
              </div>
              <div className="space-y-2 rounded-lg border border-border p-3 text-sm">
                <p className="font-medium">GL Control (2410)</p>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Payments module posted</span>
                  <span className="font-mono tabular-nums">
                    {data.currency} {data.gl_payments_module_posted}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">manual_or_other</span>
                  <span className="font-mono tabular-nums">
                    {data.currency} {data.gl_manual_or_other}
                  </span>
                </div>
                <div className="flex justify-between border-t border-border pt-2 font-semibold">
                  <span>GL advance balance</span>
                  <span className="font-mono tabular-nums">
                    {data.currency} {data.gl_advance_balance}
                  </span>
                </div>
                <div className="flex justify-between pt-1 font-semibold">
                  <span>Variance</span>
                  <span
                    className={`font-mono tabular-nums ${
                      data.is_reconciled ? "text-success" : "text-danger"
                    }`}
                  >
                    {data.currency} {data.variance}
                  </span>
                </div>
              </div>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function CustomerOutstandingPanel() {
  const { hasPermission } = useAuth();
  const canRead = hasPermission(RECEIPTS_PERMS.READ);
  const canReadCustomers = hasPermission("crm:accounts:read");

  const [customerId, setCustomerId] = useState("");
  const [asOfDate, setAsOfDate] = useState(todayIso());

  const customersQuery = useAllCrmAccounts({}, canRead && canReadCustomers);
  const outQuery = useCustomerOutstanding(
    customerId,
    asOfDate,
    Boolean(canRead && customerId && asOfDate)
  );
  const out = outQuery.data;

  if (!canRead) return null;

  return (
    <Card>
      <CardHeader className="flex flex-col gap-4 sm:flex-row sm:flex-wrap sm:items-end sm:justify-between">
        <div className="space-y-1">
          <CardTitle>Customer Outstanding Report</CardTitle>
          <CardDescription>
            Authoritative dated AR balance and available Customer Advance (2410) per customer.
          </CardDescription>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1">
            <Label htmlFor="custOutSelect">Customer</Label>
            <Select
              id="custOutSelect"
              value={customerId}
              onChange={(e) => setCustomerId(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            >
              <option value="">Select customer…</option>
              {(customersQuery.data?.items ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          </div>
          <div className="space-y-1">
            <Label htmlFor="custOutAsOf">As-of Date</Label>
            <Input
              id="custOutAsOf"
              type="date"
              value={asOfDate}
              onChange={(e) => setAsOfDate(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            />
          </div>
        </div>
      </CardHeader>
      <CardContent>
        {!customerId ? (
          <p className="text-sm text-muted-foreground">
            Select a customer to view dated receivable and advance balances.
          </p>
        ) : outQuery.isLoading ? (
          <Skeleton className="h-28 w-full" />
        ) : outQuery.isError || !out ? (
          <ErrorState
            message="Customer outstanding balance is unavailable."
            onRetry={() => void outQuery.refetch()}
          />
        ) : (
          <div className="grid gap-3 text-sm sm:grid-cols-3">
            <div className="rounded-lg border border-border p-3">
              <p className="text-xs text-muted-foreground">Issued Invoices</p>
              <p className="mt-1 font-mono font-semibold tabular-nums">
                {out.currency} {out.issued_invoices_total}
              </p>
              <p className="mt-1 text-xs text-muted-foreground">
                +DN {out.issued_debit_notes_total} / −CN {out.issued_credit_notes_total}
              </p>
            </div>
            <div className="rounded-lg border border-border p-3">
              <p className="text-xs text-muted-foreground">Net Applied Receipts</p>
              <p className="mt-1 font-mono font-semibold tabular-nums">
                {out.currency} {out.net_applied_receipts}
              </p>
            </div>
            <div className="rounded-lg border border-border p-3">
              <p className="text-xs text-muted-foreground">Outstanding / Advance</p>
              <p className="mt-1 font-mono font-semibold tabular-nums">
                {out.currency} {out.outstanding_receivable}
              </p>
              <p className="mt-1 text-xs text-muted-foreground">
                Advance (2410): {out.currency} {out.available_customer_advance}
              </p>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
