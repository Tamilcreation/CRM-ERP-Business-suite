"use client";

import { Download, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import {
  AP_PERMS,
  ApBillStatusBadge,
  ApCaReviewNotice,
  ApFeedback,
  ApMatchStatusBadge,
} from "@/components/finance/ap-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Pagination } from "@/components/ui/pagination";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAllSuppliers, useApBills } from "@/hooks/use-ap";
import { useAuth } from "@/hooks/use-auth";
import { exportApBillsCsv } from "@/services/ap";
import { toast } from "@/stores/toast-store";
import type { ApBillStatus } from "@/types/ap";

const PAGE_SIZE = 25;

export default function ApBillsPage() {
  return (
    <FinanceRouteGuard permission={AP_PERMS.BILLS_READ} title="Supplier Bills">
      <Suspense fallback={<Skeleton className="h-64 w-full" />}>
        <ApBillsContent />
      </Suspense>
    </FinanceRouteGuard>
  );
}

function ApBillsContent() {
  const searchParams = useSearchParams();
  const initialSupplierId = searchParams.get("supplier_id") ?? "";
  const initialPoId = searchParams.get("purchase_order_id") ?? "";
  const initialGrnId = searchParams.get("goods_receipt_id") ?? "";

  const { hasPermission } = useAuth();
  const canCreate = hasPermission(AP_PERMS.BILLS_CREATE);
  const canExport = hasPermission(AP_PERMS.BILLS_EXPORT);
  const canReadSuppliers = hasPermission("procurement:suppliers:read");

  const [q, setQ] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [supplierFilter, setSupplierFilter] = useState<string>(initialSupplierId);
  const [offset, setOffset] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);

  const suppliersQuery = useAllSuppliers({}, canReadSuppliers);
  const billsQuery = useApBills({
    q: q.trim() || undefined,
    status: (statusFilter as ApBillStatus) || undefined,
    supplier_id: supplierFilter || undefined,
    purchase_order_id: initialPoId || undefined,
    goods_receipt_id: initialGrnId || undefined,
    limit: PAGE_SIZE,
    offset,
  });

  async function handleExportCsv() {
    setActionError(null);
    setExporting(true);
    try {
      const csvText = await exportApBillsCsv({
        q: q.trim() || undefined,
        status: (statusFilter as ApBillStatus) || undefined,
        supplier_id: supplierFilter || undefined,
        purchase_order_id: initialPoId || undefined,
        goods_receipt_id: initialGrnId || undefined,
      });
      const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "ap-supplier-bills.csv";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast({ title: "Exported supplier bills CSV.", variant: "success" });
    } catch (err) {
      setActionError(err);
    } finally {
      setExporting(false);
    }
  }

  const rows = billsQuery.data?.items ?? [];
  const total = billsQuery.data?.total ?? 0;

  return (
    <div className="min-w-0 space-y-6">
      <Breadcrumbs
        items={[
          { label: "Finance", href: "/finance" },
          { label: "Supplier Bills" },
        ]}
      />

      <PageHeader
        title="Supplier Bills"
        description="Accounts Payable bills for PO goods receipts, services, and standalone expenses with 3-way matching and immutable posted snapshots."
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
                <Download className="mr-1.5 h-4 w-4" aria-hidden="true" />
                {exporting ? "Exporting..." : "Export CSV"}
              </Button>
            ) : null}
            {canCreate ? (
              <Button asChild className="min-h-[44px] sm:min-h-0">
                <Link href="/finance/bills/new">
                  <Plus className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  New Supplier Bill
                </Link>
              </Button>
            ) : null}
          </div>
        }
      />

      <ApCaReviewNotice />
      <ApFeedback error={actionError} fallback="Export failed." />

      <Card>
        <CardContent className="grid gap-3 pt-5 sm:grid-cols-2 lg:grid-cols-4">
          <div className="relative sm:col-span-2">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
              aria-hidden="true"
            />
            <Input
              aria-label="Search supplier bills"
              placeholder="Search bill #, supplier invoice #, or supplier..."
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                setOffset(0);
              }}
              className="min-h-[44px] pl-9 sm:min-h-0"
            />
          </div>

          <Select
            aria-label="Filter by bill status"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setOffset(0);
            }}
            className="min-h-[44px] sm:min-h-0"
          >
            <option value="">All statuses</option>
            <option value="draft">Draft</option>
            <option value="pending_approval">Pending Override</option>
            <option value="posted">Posted</option>
            <option value="void">Void</option>
          </Select>

          <Select
            aria-label="Filter by supplier"
            value={supplierFilter}
            onChange={(e) => {
              setSupplierFilter(e.target.value);
              setOffset(0);
            }}
            className="min-h-[44px] sm:min-h-0"
          >
            <option value="">All suppliers</option>
            {(suppliersQuery.data?.items ?? []).map((sup) => (
              <option key={sup.id} value={sup.id}>
                {sup.code} — {sup.name}
              </option>
            ))}
          </Select>
        </CardContent>
      </Card>

      {initialPoId || initialGrnId ? (
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <span>Active reference filter:</span>
          {initialPoId ? <Badge variant="outline">PO {initialPoId.slice(0, 8)}</Badge> : null}
          {initialGrnId ? <Badge variant="outline">GRN {initialGrnId.slice(0, 8)}</Badge> : null}
          <Link href="/finance/bills" className="text-primary hover:underline">
            Clear reference filter
          </Link>
        </div>
      ) : null}

      {billsQuery.isLoading ? (
        <Skeleton className="h-64 w-full" />
      ) : billsQuery.isError ? (
        <ErrorState
          message="Could not load supplier bills."
          onRetry={() => void billsQuery.refetch()}
        />
      ) : rows.length === 0 ? (
        <EmptyState
          title="No supplier bills found"
          description="Adjust your filters or create a new draft supplier bill."
          action={
            canCreate ? (
              <Button asChild className="min-h-[44px] sm:min-h-0">
                <Link href="/finance/bills/new">New Supplier Bill</Link>
              </Button>
            ) : undefined
          }
        />
      ) : (
        <Card>
          <CardContent className="pt-4">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[820px] text-left text-sm">
                <thead>
                  <tr className="border-b border-border text-xs text-muted-foreground">
                    <th className="py-2 pr-3">Bill #</th>
                    <th className="py-2 pr-3">Supplier Invoice #</th>
                    <th className="py-2 pr-3">Supplier</th>
                    <th className="py-2 pr-3">Kind</th>
                    <th className="py-2 pr-3">Posting Date</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2 pr-3">3-Way Match</th>
                    <th className="py-2 text-right">Grand Total</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((bill) => (
                    <tr
                      key={bill.id}
                      className="border-b border-border/50 last:border-0 hover:bg-surface-subtle/60"
                    >
                      <td className="py-3 pr-3 font-mono text-xs">
                        <Link
                          href={`/finance/bills/${bill.id}`}
                          className="font-medium text-primary hover:underline"
                        >
                          {bill.bill_number ?? "DRAFT"}
                        </Link>
                      </td>
                      <td className="py-3 pr-3 font-mono text-xs">
                        {bill.supplier_invoice_number}
                        <span className="block text-[11px] text-muted-foreground">
                          FY {bill.supplier_invoice_fy_code}
                        </span>
                      </td>
                      <td className="py-3 pr-3">{bill.supplier_name_snapshot}</td>
                      <td className="py-3 pr-3">
                        <Badge variant="outline">{bill.bill_kind}</Badge>
                      </td>
                      <td className="py-3 pr-3 font-mono text-xs tabular-nums">
                        {bill.posting_date}
                      </td>
                      <td className="py-3 pr-3">
                        <ApBillStatusBadge status={bill.status} />
                      </td>
                      <td className="py-3 pr-3">
                        <ApMatchStatusBadge status={bill.match_status} />
                      </td>
                      <td className="py-3 text-right font-mono text-xs font-medium tabular-nums">
                        {bill.currency} {bill.grand_total}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="mt-4">
              <Pagination
                total={total}
                offset={offset}
                limit={PAGE_SIZE}
                visibleCount={rows.length}
                itemLabel="supplier bills"
                onOffsetChange={setOffset}
              />
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
