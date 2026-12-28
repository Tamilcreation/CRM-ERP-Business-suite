"use client";

import { Download, Plus, Search, SlidersHorizontal } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import {
  PaymentsCaNotice,
  PaymentsFeedback,
  PaymentStatusBadge,
  RECEIPTS_PERMS,
  paymentMethodLabel,
} from "@/components/finance/payments-helpers";
import { PageHeader } from "@/components/layout/page-header";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Pagination } from "@/components/ui/pagination";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAllCrmAccounts } from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import { useReceipts } from "@/hooks/use-payments";
import { exportReceiptsCsv } from "@/services/payments";
import { toast } from "@/stores/toast-store";
import type { PaymentStatus } from "@/types/payments";

const PAGE_SIZE = 25;

export default function CustomerReceiptsPage() {
  return (
    <FinanceRouteGuard permission={RECEIPTS_PERMS.READ} title="Customer Receipts">
      <Suspense fallback={<Skeleton className="h-64 w-full" />}>
        <ReceiptsListContent />
      </Suspense>
    </FinanceRouteGuard>
  );
}

function ReceiptsListContent() {
  const searchParams = useSearchParams();
  const initialCustomer = searchParams.get("crm_account_id") ?? "";

  const { hasPermission } = useAuth();
  const canCreate = hasPermission(RECEIPTS_PERMS.CREATE);
  const canExport = hasPermission(RECEIPTS_PERMS.EXPORT);
  const canManage = hasPermission(RECEIPTS_PERMS.MANAGE_SETTINGS);
  const canReadCustomers = hasPermission("crm:accounts:read");

  const [q, setQ] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [customerFilter, setCustomerFilter] = useState<string>(initialCustomer);
  const [offset, setOffset] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);

  const customersQuery = useAllCrmAccounts({}, canReadCustomers);
  const customerNameById = new Map(
    (customersQuery.data?.items ?? []).map((c) => [c.id, c.name])
  );

  const receiptsQuery = useReceipts({
    q: q.trim() || undefined,
    status: (statusFilter as PaymentStatus) || undefined,
    crm_account_id: customerFilter || undefined,
    limit: PAGE_SIZE,
    offset,
  });

  async function handleExportCsv() {
    setActionError(null);
    setExporting(true);
    try {
      const csvText = await exportReceiptsCsv({
        q: q.trim() || undefined,
        status: (statusFilter as PaymentStatus) || undefined,
        crm_account_id: customerFilter || undefined,
      });
      const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "customer-receipts.csv";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast({ title: "Exported customer receipts CSV.", variant: "success" });
    } catch (err) {
      setActionError(err);
    } finally {
      setExporting(false);
    }
  }

  const rows = receiptsQuery.data?.items ?? [];
  const total = receiptsQuery.data?.total ?? 0;

  return (
    <div className="min-w-0 space-y-6">
      <Breadcrumbs
        items={[
          { label: "Finance", href: "/finance" },
          { label: "Customer Receipts" },
        ]}
      />

      <PageHeader
        title="Customer Receipts"
        description="Track customer receipts, advances (2410), and AR invoice allocations with immutable posted events and balanced GL journals."
        actions={
          <div className="flex flex-wrap gap-2">
            {canManage ? (
              <Link href="/finance/receipts/settings">
                <Button
                  type="button"
                  variant="outline"
                  className="min-h-[44px] sm:min-h-0"
                >
                  <SlidersHorizontal className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  Settings
                </Button>
              </Link>
            ) : null}
            {canExport ? (
              <Button
                type="button"
                variant="outline"
                disabled={exporting}
                className="min-h-[44px] sm:min-h-0"
                onClick={() => void handleExportCsv()}
              >
                <Download className="mr-1.5 h-4 w-4" aria-hidden="true" />
                {exporting ? "Exporting..." : "Export CSV"}
              </Button>
            ) : null}
            {canCreate ? (
              <Link href="/finance/receipts/new">
                <Button type="button" className="min-h-[44px] sm:min-h-0">
                  <Plus className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  New Receipt
                </Button>
              </Link>
            ) : null}
          </div>
        }
      />

      <PaymentsCaNotice />
      <PaymentsFeedback error={actionError} fallback="Could not export receipts CSV." />

      <Card>
        <CardContent className="space-y-4 pt-4">
          <div className="grid gap-3 md:grid-cols-3">
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-muted-foreground"
                aria-hidden="true"
              />
              <Input
                aria-label="Search receipts"
                placeholder="Search number, UTR, or voucher…"
                value={q}
                onChange={(e) => {
                  setQ(e.target.value);
                  setOffset(0);
                }}
                className="min-h-[44px] pl-9 sm:min-h-0"
              />
            </div>
            <Select
              aria-label="Filter by status"
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setOffset(0);
              }}
              className="min-h-[44px] sm:min-h-0"
            >
              <option value="">All statuses</option>
              <option value="draft">Draft</option>
              <option value="submitted">Submitted</option>
              <option value="posted">Posted</option>
              <option value="reversed">Reversed</option>
              <option value="cancelled">Cancelled</option>
            </Select>
            <Select
              aria-label="Filter by customer"
              value={customerFilter}
              onChange={(e) => {
                setCustomerFilter(e.target.value);
                setOffset(0);
              }}
              className="min-h-[44px] sm:min-h-0"
            >
              <option value="">All customers</option>
              {(customersQuery.data?.items ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          </div>

          {customerFilter ? (
            <div
              role="note"
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-surface-subtle px-3 py-2 text-xs text-muted-foreground"
            >
              <span>
                Showing all receipts for{" "}
                <strong className="font-medium text-foreground">
                  {customerNameById.get(customerFilter) ?? customerFilter.slice(0, 8)}
                </strong>{" "}
                (customer-wide, not filtered to a single invoice).
              </span>
              <button
                type="button"
                className="font-medium text-primary underline-offset-2 hover:underline"
                onClick={() => {
                  setCustomerFilter("");
                  setOffset(0);
                }}
              >
                Clear filter
              </button>
            </div>
          ) : null}

          {receiptsQuery.isLoading ? (
            <Skeleton className="h-48 w-full" />
          ) : receiptsQuery.isError ? (
            <ErrorState
              message="Could not load customer receipts."
              onRetry={() => void receiptsQuery.refetch()}
            />
          ) : rows.length === 0 ? (
            <EmptyState
              title="No customer receipts found"
              description="Record a receipt to track incoming customer funds and settle open AR invoices."
            />
          ) : (
            <div className="space-y-4">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-border text-xs uppercase text-muted-foreground">
                    <tr>
                      <th className="py-2 pr-3">Receipt #</th>
                      <th className="py-2 pr-3">Customer</th>
                      <th className="py-2 pr-3">Date</th>
                      <th className="py-2 pr-3">Method / Ref</th>
                      <th className="py-2 pr-3 text-right">Amount</th>
                      <th className="py-2 pr-3 text-right">Applied</th>
                      <th className="py-2 pr-3 text-right">Unapplied</th>
                      <th className="py-2">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {rows.map((r) => (
                      <tr key={r.id} className="hover:bg-muted/40">
                        <td className="py-2.5 pr-3 font-mono">
                          <Link
                            href={`/finance/receipts/${r.id}`}
                            className="font-medium text-primary underline-offset-2 hover:underline"
                          >
                            {r.payment_number ?? "DRAFT"}
                          </Link>
                        </td>
                        <td className="py-2.5 pr-3">
                          {customerNameById.get(r.crm_account_id) ??
                            r.crm_account_id.slice(0, 8)}
                        </td>
                        <td className="py-2.5 pr-3 font-mono text-xs">{r.effective_date}</td>
                        <td className="py-2.5 pr-3 text-xs">
                          <p>{paymentMethodLabel(r.method)}</p>
                          <p className="font-mono text-muted-foreground">
                            {r.canonical_transaction_id ?? r.cash_voucher_no ?? r.raw_reference ?? "—"}
                          </p>
                        </td>
                        <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                          {r.currency} {r.gross_amount}
                        </td>
                        <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                          {r.currency} {r.allocated_amount}
                        </td>
                        <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                          {r.currency} {r.available_advance}
                        </td>
                        <td className="py-2.5">
                          <PaymentStatusBadge status={r.status} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <Pagination
                total={total}
                offset={offset}
                limit={PAGE_SIZE}
                visibleCount={rows.length}
                itemLabel="receipts"
                onOffsetChange={setOffset}
              />
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
