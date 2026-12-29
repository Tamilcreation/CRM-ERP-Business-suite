"use client";

import { Download, Plus, Search, SlidersHorizontal } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import {
  PaymentStatusBadge,
  paymentMethodLabel,
} from "@/components/finance/payments-helpers";
import {
  SUPPLIER_PAYMENTS_PERMS,
  SupplierPaymentsCaNotice,
  SupplierPaymentsFeedback,
} from "@/components/finance/supplier-payments-helpers";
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
import { useAllSuppliers } from "@/hooks/use-ap";
import { useAuth } from "@/hooks/use-auth";
import { useSupplierPayments } from "@/hooks/use-supplier-payments";
import { exportSupplierPaymentsCsv } from "@/services/supplier-payments";
import { toast } from "@/stores/toast-store";
import type { PaymentStatus } from "@/types/payments";

const PAGE_SIZE = 25;

export default function SupplierPaymentsPage() {
  return (
    <FinanceRouteGuard
      permission={SUPPLIER_PAYMENTS_PERMS.READ}
      title="Supplier Payments"
    >
      <Suspense fallback={<Skeleton className="h-64 w-full" />}>
        <SupplierPaymentsListContent />
      </Suspense>
    </FinanceRouteGuard>
  );
}

function SupplierPaymentsListContent() {
  const searchParams = useSearchParams();
  const initialSupplier = searchParams.get("supplier_id") ?? "";

  const { hasPermission } = useAuth();
  const canCreate = hasPermission(SUPPLIER_PAYMENTS_PERMS.CREATE);
  const canExport = hasPermission(SUPPLIER_PAYMENTS_PERMS.EXPORT);
  const canManage = hasPermission(SUPPLIER_PAYMENTS_PERMS.MANAGE_SETTINGS);
  const canReadSuppliers = hasPermission("procurement:suppliers:read");

  const [q, setQ] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [supplierFilter, setSupplierFilter] = useState<string>(initialSupplier);
  const [offset, setOffset] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);

  const suppliersQuery = useAllSuppliers({}, canReadSuppliers);
  const supplierNameById = new Map(
    (suppliersQuery.data?.items ?? []).map((s) => [s.id, s.name])
  );

  const paymentsQuery = useSupplierPayments({
    q: q.trim() || undefined,
    status: (statusFilter as PaymentStatus) || undefined,
    supplier_id: supplierFilter || undefined,
    limit: PAGE_SIZE,
    offset,
  });

  async function handleExportCsv() {
    setActionError(null);
    setExporting(true);
    try {
      const csvText = await exportSupplierPaymentsCsv({
        q: q.trim() || undefined,
        status: (statusFilter as PaymentStatus) || undefined,
        supplier_id: supplierFilter || undefined,
      });
      const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "supplier-payments.csv";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast({ title: "Exported supplier payments CSV.", variant: "success" });
    } catch (err) {
      setActionError(err);
    } finally {
      setExporting(false);
    }
  }

  const rows = paymentsQuery.data?.items ?? [];
  const total = paymentsQuery.data?.total ?? 0;

  return (
    <div className="min-w-0 space-y-6">
      <Breadcrumbs
        items={[
          { label: "Finance", href: "/finance" },
          { label: "Supplier Payments" },
        ]}
      />

      <PageHeader
        title="Supplier Payments"
        description="Track supplier disbursements, advances (1410), and AP bill allocations with immutable posted events and balanced GL journals."
        actions={
          <div className="flex flex-wrap gap-2">
            {canManage ? (
              <Link href="/finance/supplier-payments/settings">
                <Button
                  type="button"
                  variant="outline"
                  className="min-h-[44px] sm:min-h-0"
                >
                  <SlidersHorizontal
                    className="mr-1.5 h-4 w-4"
                    aria-hidden="true"
                  />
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
              <Link href="/finance/supplier-payments/new">
                <Button type="button" className="min-h-[44px] sm:min-h-0">
                  <Plus className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  New Payment
                </Button>
              </Link>
            ) : null}
          </div>
        }
      />

      <SupplierPaymentsCaNotice />
      <SupplierPaymentsFeedback
        error={actionError}
        fallback="Could not export supplier payments CSV."
      />

      <Card>
        <CardContent className="space-y-4 pt-4">
          <div className="grid gap-3 md:grid-cols-3">
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-muted-foreground"
                aria-hidden="true"
              />
              <Input
                aria-label="Search supplier payments"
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
              aria-label="Filter by supplier"
              value={supplierFilter}
              onChange={(e) => {
                setSupplierFilter(e.target.value);
                setOffset(0);
              }}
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

          {supplierFilter ? (
            <div
              role="note"
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-surface-subtle px-3 py-2 text-xs text-muted-foreground"
            >
              <span>
                Showing all payments for{" "}
                <strong className="font-medium text-foreground">
                  {supplierNameById.get(supplierFilter) ??
                    supplierFilter.slice(0, 8)}
                </strong>{" "}
                (supplier-wide — results are not limited to a single bill).
              </span>
              <button
                type="button"
                className="font-medium text-primary underline-offset-2 hover:underline"
                onClick={() => {
                  setSupplierFilter("");
                  setOffset(0);
                }}
              >
                Clear filter
              </button>
            </div>
          ) : null}

          {paymentsQuery.isLoading ? (
            <Skeleton className="h-48 w-full" />
          ) : paymentsQuery.isError ? (
            <ErrorState
              message="Could not load supplier payments."
              onRetry={() => void paymentsQuery.refetch()}
            />
          ) : rows.length === 0 ? (
            <EmptyState
              title="No supplier payments found"
              description="Record a supplier payment to track disbursements and settle posted AP bills."
            />
          ) : (
            <div className="space-y-4">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-border text-xs uppercase text-muted-foreground">
                    <tr>
                      <th className="py-2 pr-3">Payment #</th>
                      <th className="py-2 pr-3">Supplier</th>
                      <th className="py-2 pr-3">Date</th>
                      <th className="py-2 pr-3">Method / Ref</th>
                      <th className="py-2 pr-3 text-right">Amount</th>
                      <th className="py-2 pr-3 text-right">Applied</th>
                      <th className="py-2 pr-3 text-right">Advance</th>
                      <th className="py-2">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {rows.map((p) => (
                      <tr key={p.id} className="hover:bg-muted/40">
                        <td className="py-2.5 pr-3 font-mono">
                          <Link
                            href={`/finance/supplier-payments/${p.id}`}
                            className="font-medium text-primary underline-offset-2 hover:underline"
                          >
                            {p.payment_number ?? "DRAFT"}
                          </Link>
                        </td>
                        <td className="py-2.5 pr-3">
                          {supplierNameById.get(p.supplier_id) ??
                            p.supplier_id.slice(0, 8)}
                        </td>
                        <td className="py-2.5 pr-3 font-mono text-xs">
                          {p.effective_date}
                        </td>
                        <td className="py-2.5 pr-3 text-xs">
                          <p>{paymentMethodLabel(p.method)}</p>
                          <p className="font-mono text-muted-foreground">
                            {p.canonical_transaction_id ??
                              p.cash_voucher_no ??
                              p.raw_reference ??
                              "—"}
                          </p>
                        </td>
                        <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                          {p.currency} {p.gross_amount}
                        </td>
                        <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                          {p.currency} {p.allocated_amount}
                        </td>
                        <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                          {p.currency} {p.available_advance}
                        </td>
                        <td className="py-2.5">
                          <PaymentStatusBadge status={p.status} />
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
                itemLabel="supplier payments"
                onOffsetChange={setOffset}
              />
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
