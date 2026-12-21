"use client";

import { Download, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import {
  AR_PERMS,
  ArFeedback,
  ArStatusBadge,
  SupplyTypeBadge,
} from "@/components/finance/ar-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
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
import { useArInvoices } from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import { exportArInvoicesCsv } from "@/services/ar";
import { toast } from "@/stores/toast-store";
import type { InvoiceStatus } from "@/types/ar";

const PAGE_SIZE = 25;

export default function ArInvoicesPage() {
  const { hasPermission } = useAuth();
  const canCreate = hasPermission(AR_PERMS.INVOICES_CREATE);
  const canExport = hasPermission(AR_PERMS.INVOICES_EXPORT);

  const [q, setQ] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [offset, setOffset] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);

  const invoicesQuery = useArInvoices({
    q: q.trim() || undefined,
    status: (statusFilter as InvoiceStatus) || undefined,
    date_from: dateFrom || undefined,
    date_to: dateTo || undefined,
    limit: PAGE_SIZE,
    offset,
  });

  async function handleExportCsv() {
    setActionError(null);
    setExporting(true);
    try {
      const csvText = await exportArInvoicesCsv({
        status: (statusFilter as InvoiceStatus) || undefined,
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
      });
      const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "ar-invoices.csv";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast({ title: "Exported AR invoices CSV.", variant: "success" });
    } catch (err) {
      setActionError(err);
    } finally {
      setExporting(false);
    }
  }

  const rows = invoicesQuery.data?.items ?? [];
  const total = invoicesQuery.data?.total ?? 0;

  return (
    <FinanceRouteGuard
      permission={AR_PERMS.INVOICES_READ}
      title="AR Invoices"
    >
      <div className="space-y-6">
        <Breadcrumbs
          items={[
            { label: "Finance", href: "/finance" },
            { label: "AR Invoices" },
          ]}
        />

        <PageHeader
          title="AR Invoices"
          description="Draft, issued, and void customer tax invoices with immutable snapshots and Rule 46(b) FY numbering."
          actions={
            <div className="flex flex-wrap gap-2">
              {canExport ? (
                <Button
                  type="button"
                  variant="outline"
                  className="min-h-[44px] sm:min-h-0"
                  disabled={exporting}
                  onClick={() => void handleExportCsv()}
                >
                  <Download className="mr-1.5 h-4 w-4" />
                  {exporting ? "Exporting..." : "Export CSV"}
                </Button>
              ) : null}
              {canCreate ? (
                <Button asChild className="min-h-[44px] sm:min-h-0">
                  <Link href="/finance/invoices/new">
                    <Plus className="mr-1.5 h-4 w-4" />
                    New invoice
                  </Link>
                </Button>
              ) : null}
            </div>
          }
        />

        <ArFeedback error={actionError} fallback="AR invoice action failed." />

        <Card>
          <CardContent className="space-y-4 p-4 sm:p-6">
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  aria-label="Search invoices"
                  placeholder="Invoice # or customer..."
                  className="pl-9"
                  value={q}
                  onChange={(e) => {
                    setQ(e.target.value);
                    setOffset(0);
                  }}
                />
              </div>
              <Select
                aria-label="Filter by invoice status"
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setOffset(0);
                }}
              >
                <option value="">All statuses</option>
                <option value="draft">Draft</option>
                <option value="issued">Issued</option>
                <option value="void">Void</option>
              </Select>
              <Input
                type="date"
                aria-label="Date from"
                value={dateFrom}
                onChange={(e) => {
                  setDateFrom(e.target.value);
                  setOffset(0);
                }}
              />
              <Input
                type="date"
                aria-label="Date to"
                value={dateTo}
                onChange={(e) => {
                  setDateTo(e.target.value);
                  setOffset(0);
                }}
              />
            </div>

            {invoicesQuery.isLoading ? (
              <div className="space-y-2">
                <Skeleton className="h-10 w-full" />
                <Skeleton className="h-10 w-full" />
                <Skeleton className="h-10 w-full" />
              </div>
            ) : invoicesQuery.isError ? (
              <ErrorState
                message="Could not load AR invoices."
                onRetry={() => void invoicesQuery.refetch()}
              />
            ) : rows.length === 0 ? (
              <EmptyState
                title="No AR invoices found"
                description="Create a manual invoice draft or generate one from a confirmed Sales Order."
                action={
                  canCreate ? (
                    <Button asChild>
                      <Link href="/finance/invoices/new">
                        <Plus className="mr-1.5 h-4 w-4" />
                        Create invoice draft
                      </Link>
                    </Button>
                  ) : undefined
                }
              />
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[820px] text-left text-sm">
                    <thead>
                      <tr className="border-b border-border text-xs uppercase tracking-wide text-muted-foreground">
                        <th className="py-2.5 pr-4">Number</th>
                        <th className="py-2.5 pr-4">Customer</th>
                        <th className="py-2.5 pr-4">Date</th>
                        <th className="py-2.5 pr-4">Supply</th>
                        <th className="py-2.5 pr-4">Status</th>
                        <th className="py-2.5 pr-4 text-right">Tax</th>
                        <th className="py-2.5 pr-4 text-right">Grand Total</th>
                        <th className="py-2.5 text-right">Action</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {rows.map((inv) => (
                        <tr key={inv.id} className="hover:bg-surface-hover">
                          <td className="py-3 pr-4 font-mono font-medium">
                            {inv.invoice_number ?? "DRAFT"}
                          </td>
                          <td className="py-3 pr-4">
                            {inv.customer_name_snapshot ?? inv.crm_account_id.slice(0, 8)}
                          </td>
                          <td className="py-3 pr-4 font-mono text-xs text-muted-foreground">
                            {inv.invoice_date}
                          </td>
                          <td className="py-3 pr-4">
                            <SupplyTypeBadge supplyType={inv.supply_type} />
                          </td>
                          <td className="py-3 pr-4">
                            <ArStatusBadge status={inv.status} />
                          </td>
                          <td className="py-3 pr-4 text-right font-mono tabular-nums text-muted-foreground">
                            {inv.currency} {inv.tax_total}
                          </td>
                          <td className="py-3 pr-4 text-right font-mono font-medium tabular-nums">
                            {inv.currency} {inv.grand_total}
                          </td>
                          <td className="py-3 text-right">
                            <Button
                              asChild
                              size="sm"
                              variant="outline"
                              className="min-h-[44px] sm:min-h-0"
                            >
                              <Link href={`/finance/invoices/${inv.id}`}>View</Link>
                            </Button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <Pagination
                  total={total}
                  limit={PAGE_SIZE}
                  offset={offset}
                  visibleCount={rows.length}
                  itemLabel="invoices"
                  onOffsetChange={setOffset}
                />
              </>
            )}
          </CardContent>
        </Card>
      </div>
    </FinanceRouteGuard>
  );
}
