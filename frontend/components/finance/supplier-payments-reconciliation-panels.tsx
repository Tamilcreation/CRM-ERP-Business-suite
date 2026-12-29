"use client";

import { AlertTriangle, CheckCircle2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { AP_PERMS } from "@/components/finance/ap-helpers";
import {
  SUPPLIER_PAYMENTS_PERMS,
  SupplierPaymentsCaNotice,
} from "@/components/finance/supplier-payments-helpers";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAllSuppliers, useSupplierOutstanding } from "@/hooks/use-ap";
import { useAuth } from "@/hooks/use-auth";
import {
  useApOpenItems,
  useSupplierAdvancesReconciliation,
} from "@/hooks/use-supplier-payments";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export function SupplierAdvancesPanel() {
  const { hasPermission } = useAuth();
  const canRead = hasPermission(AP_PERMS.RECONCILIATION_READ);
  const [asOfDate, setAsOfDate] = useState(todayIso());
  const query = useSupplierAdvancesReconciliation(asOfDate, canRead);
  const data = query.data;

  if (!canRead) return null;

  return (
    <Card>
      <CardHeader className="flex flex-col gap-4 sm:flex-row sm:flex-wrap sm:items-end sm:justify-between">
        <div className="space-y-1">
          <CardTitle>Supplier Advances Reconciliation (1410)</CardTitle>
          <CardDescription>
            Reconciles immutable supplier payment events (P + R − (A + U))
            against the GL Supplier Advances asset account (debit − credit).
          </CardDescription>
        </div>
        <div className="space-y-1">
          <Label htmlFor="supAdvReconAsOf">As-of Date</Label>
          <Input
            id="supAdvReconAsOf"
            type="date"
            value={asOfDate}
            onChange={(e) => setAsOfDate(e.target.value)}
            className="min-h-[44px] sm:min-h-0"
          />
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <SupplierPaymentsCaNotice />
        {query.isLoading ? (
          <Skeleton className="h-36 w-full" />
        ) : query.isError || !data ? (
          <ErrorState
            message="Supplier Advances reconciliation is unavailable. Unavailable values are never displayed as zero."
            onRetry={() => void query.refetch()}
          />
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface px-4 py-3">
              <div>
                <p className="text-sm font-medium">
                  Account:{" "}
                  <span className="font-mono">{data.advance_account_code}</span>
                </p>
                <p className="text-xs text-muted-foreground">
                  As of {data.as_of_date} ({data.currency})
                </p>
              </div>
              <Badge variant={data.is_reconciled ? "success" : "danger"}>
                {data.is_reconciled ? (
                  <span className="flex items-center gap-1">
                    <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />{" "}
                    Reconciled (0.00)
                  </span>
                ) : (
                  <span className="flex items-center gap-1">
                    <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />{" "}
                    Variance
                  </span>
                )}
              </Badge>
            </div>
            <div className="grid gap-4 md:grid-cols-2">
              <div className="space-y-2 rounded-lg border border-border p-3 text-sm">
                <p className="font-medium">Subledger Events</p>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">
                    Gross effective payments (P+R)
                  </span>
                  <span className="font-mono tabular-nums">
                    {data.currency} {data.gross_effective_payments}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">
                    Net applied allocations (−)
                  </span>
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
                <p className="font-medium">GL Control (1410)</p>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">
                    Payments module posted
                  </span>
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

export function SupplierOutstandingPanel() {
  const { hasPermission } = useAuth();
  const canReadRecon = hasPermission(AP_PERMS.RECONCILIATION_READ);
  const canReadSuppliers = hasPermission("procurement:suppliers:read");
  const [supplierId, setSupplierId] = useState("");
  const [asOfDate, setAsOfDate] = useState(todayIso());

  const suppliersQuery = useAllSuppliers({}, canReadRecon && canReadSuppliers);
  const outQuery = useSupplierOutstanding(
    supplierId,
    asOfDate,
    Boolean(canReadRecon && supplierId)
  );
  const data = outQuery.data;

  if (!canReadRecon) return null;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Supplier Outstanding &amp; Advance Summary</CardTitle>
        <CardDescription>
          Authoritative as-of-date payable balance (bills + credit notes − debit
          notes − applied payments) and unallocated supplier advance (1410).
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-3 md:grid-cols-2">
          <div className="space-y-1">
            <Label htmlFor="supOutSelect">Supplier</Label>
            <Select
              id="supOutSelect"
              value={supplierId}
              onChange={(e) => setSupplierId(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            >
              <option value="">Select supplier…</option>
              {(suppliersQuery.data?.items ?? []).map((s) => (
                <option key={s.id} value={s.id}>
                  {s.code} — {s.name}
                </option>
              ))}
            </Select>
          </div>
          <div className="space-y-1">
            <Label htmlFor="supOutAsOf">As-of Date</Label>
            <Input
              id="supOutAsOf"
              type="date"
              value={asOfDate}
              onChange={(e) => setAsOfDate(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            />
          </div>
        </div>

        {!supplierId ? (
          <p className="text-sm text-muted-foreground">
            Choose a supplier to inspect payable balance and available advance.
          </p>
        ) : outQuery.isLoading ? (
          <Skeleton className="h-28 w-full" />
        ) : outQuery.isError || !data ? (
          <ErrorState
            message="Could not load supplier outstanding summary."
            onRetry={() => void outQuery.refetch()}
          />
        ) : (
          <div className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
            <div className="rounded-lg border border-border p-3">
              <p className="text-xs text-muted-foreground">Posted Bills (+)</p>
              <p className="mt-1 font-mono font-semibold tabular-nums">
                {data.currency} {data.posted_bills_total}
              </p>
            </div>
            <div className="rounded-lg border border-border p-3">
              <p className="text-xs text-muted-foreground">
                Credit / Debit Notes (+ / −)
              </p>
              <p className="mt-1 font-mono text-xs tabular-nums">
                +{data.posted_credit_notes_total} / −
                {data.posted_debit_notes_total}
              </p>
            </div>
            <div className="rounded-lg border border-border p-3">
              <p className="text-xs text-muted-foreground">
                Applied Payments (−)
              </p>
              <p className="mt-1 font-mono font-semibold tabular-nums">
                {data.currency} {data.amount_paid}
              </p>
            </div>
            <div className="rounded-lg border border-border bg-surface-subtle p-3">
              <p className="text-xs text-muted-foreground">
                Outstanding Payable
              </p>
              <p className="mt-1 font-mono text-base font-semibold tabular-nums">
                {data.currency} {data.outstanding_balance}
              </p>
            </div>
            <div className="rounded-lg border border-border bg-surface-subtle p-3 sm:col-span-2">
              <p className="text-xs text-muted-foreground">
                Available Supplier Advance (1410)
              </p>
              <p className="mt-1 font-mono text-base font-semibold tabular-nums">
                {data.currency} {data.available_supplier_advance}
              </p>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function ApOpenItemsPanel() {
  const { hasPermission } = useAuth();
  const canRead = hasPermission(SUPPLIER_PAYMENTS_PERMS.READ);
  const canReadSuppliers = hasPermission("procurement:suppliers:read");
  const [asOfDate, setAsOfDate] = useState(todayIso());
  const [supplierId, setSupplierId] = useState("");
  const [includeSettled, setIncludeSettled] = useState(false);

  const suppliersQuery = useAllSuppliers({}, canRead && canReadSuppliers);
  const supplierNameById = new Map(
    (suppliersQuery.data?.items ?? []).map((s) => [s.id, s.name])
  );
  const query = useApOpenItems(asOfDate, supplierId, includeSettled, canRead);
  const items = query.data?.items ?? [];

  if (!canRead) return null;

  return (
    <Card>
      <CardHeader className="flex flex-col gap-4 sm:flex-row sm:flex-wrap sm:items-end sm:justify-between">
        <div className="space-y-1">
          <CardTitle>AP Open Items</CardTitle>
          <CardDescription>
            Server-authoritative bill balances as of the selected date (not
            aging buckets — aging is deferred to Phase 3D-3c).
          </CardDescription>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1">
            <Label htmlFor="apOiAsOf">As-of Date</Label>
            <Input
              id="apOiAsOf"
              type="date"
              value={asOfDate}
              onChange={(e) => setAsOfDate(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="apOiSupplier">Supplier</Label>
            <Select
              id="apOiSupplier"
              value={supplierId}
              onChange={(e) => setSupplierId(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            >
              <option value="">All suppliers</option>
              {(suppliersQuery.data?.items ?? []).map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          </div>
          <label className="flex min-h-[44px] items-center gap-2 text-xs sm:min-h-0">
            <input
              type="checkbox"
              checked={includeSettled}
              onChange={(e) => setIncludeSettled(e.target.checked)}
            />
            Include settled
          </label>
        </div>
      </CardHeader>
      <CardContent>
        {query.isLoading ? (
          <Skeleton className="h-36 w-full" />
        ) : query.isError ? (
          <ErrorState
            message="Could not load AP open items."
            onRetry={() => void query.refetch()}
          />
        ) : items.length === 0 ? (
          <EmptyState
            title="No AP open items found"
            description="No posted supplier bills match the selected date and supplier filter."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-border text-xs uppercase text-muted-foreground">
                <tr>
                  <th className="py-2 pr-3">Bill #</th>
                  <th className="py-2 pr-3">Supplier</th>
                  <th className="py-2 pr-3">Date</th>
                  <th className="py-2 pr-3 text-right">Gross</th>
                  <th className="py-2 pr-3 text-right">Paid</th>
                  <th className="py-2 text-right">Outstanding</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {items.map((item) => (
                  <tr key={item.bill_id}>
                    <td className="py-2 pr-3 font-mono">
                      <Link
                        href={`/finance/bills/${item.bill_id}`}
                        className="text-primary underline-offset-2 hover:underline"
                      >
                        {item.bill_number ?? item.supplier_invoice_number}
                      </Link>
                    </td>
                    <td className="py-2 pr-3">
                      {supplierNameById.get(item.supplier_id) ??
                        item.supplier_id.slice(0, 8)}
                    </td>
                    <td className="py-2 pr-3 font-mono text-xs">
                      {item.posting_date}
                    </td>
                    <td className="py-2 pr-3 text-right font-mono tabular-nums">
                      {item.currency} {item.gross_total}
                    </td>
                    <td className="py-2 pr-3 text-right font-mono tabular-nums">
                      {item.currency} {item.net_applied_payments}
                    </td>
                    <td className="py-2 text-right font-mono font-semibold tabular-nums">
                      {item.currency} {item.outstanding_amount}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
