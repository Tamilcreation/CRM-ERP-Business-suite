"use client";

import { ClipboardCheck, Plus, UserCheck } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { canReadCrmOwners, memberName } from "@/components/crm/work-display";
import { PageHeader } from "@/components/layout/page-header";
import { SalesBulkReassignModal } from "@/components/sales/bulk-reassign-modal";
import {
  SALES_PERMS,
  SalesFeedback,
  SalesStatusBadge,
  formatMoney,
  groupTotalsByCurrency,
} from "@/components/sales/sales-helpers";
import { SalesRouteGuard } from "@/components/sales/sales-route-guard";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Label } from "@/components/ui/label";
import { Pagination } from "@/components/ui/pagination";
import { SearchField } from "@/components/ui/search-field";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import { useAccounts, useCrmOwners } from "@/hooks/use-crm";
import { useSalesOrders } from "@/hooks/use-sales";
import type { InvoicingStatus, SalesOrder, SalesOrderStatus } from "@/types/sales";

const PAGE_SIZE = 25;

function SalesOrdersContent() {
  const { hasPermission } = useAuth();
  const canCreate = hasPermission(SALES_PERMS.ORDERS_CREATE);
  const canAssign = hasPermission(SALES_PERMS.ORDERS_ASSIGN);
  const canReadAll = hasPermission(SALES_PERMS.ORDERS_READ_ALL);
  const canListOwners = canReadCrmOwners(hasPermission);
  const canReadAccounts =
    hasPermission("crm:accounts:read") || hasPermission("crm:accounts:read_all");

  const [q, setQ] = useState("");
  const [status, setStatus] = useState<"" | SalesOrderStatus>("");
  const [invoicingStatus, setInvoicingStatus] = useState<"" | InvoicingStatus>("");
  const [ownerFilter, setOwnerFilter] = useState("");
  const [unassignedOnly, setUnassignedOnly] = useState(false);
  const [offset, setOffset] = useState(0);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [reassignOpen, setReassignOpen] = useState(false);

  const ordersQuery = useSalesOrders({
    q: q.trim() || undefined,
    status: status || undefined,
    invoicing_status: invoicingStatus || undefined,
    owner_membership_id: !unassignedOnly && ownerFilter ? ownerFilter : undefined,
    unassigned: unassignedOnly || undefined,
    limit: PAGE_SIZE,
    offset,
  });

  const ownersQuery = useCrmOwners(canListOwners);
  const accountsQuery = useAccounts({ limit: 100, offset: 0 }, canReadAccounts);

  const owners = ownersQuery.data ?? [];
  const accountMap = new Map(
    (accountsQuery.data?.items ?? []).map((a) => [a.id, a.name])
  );

  const items = ordersQuery.data?.items ?? [];
  const total = ordersQuery.data?.meta.total ?? 0;
  const currencySummaries = groupTotalsByCurrency(
    items.map((row) => ({ currency: row.currency, amount: row.grand_total }))
  );

  function toggleSelected(id: string) {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  }

  const columns: DataTableColumn<SalesOrder>[] = [
    ...(canAssign
      ? [
          {
            key: "select",
            header: "Select",
            cell: (row: SalesOrder) => (
              <input
                type="checkbox"
                checked={selectedIds.includes(row.id)}
                onChange={() => toggleSelected(row.id)}
                aria-label={`Select sales order ${row.order_number}`}
                className="h-4 w-4 rounded border-border-strong text-primary focus:ring-ring"
              />
            ),
          },
        ]
      : []),
    {
      key: "order_number",
      header: "Order #",
      cell: (row) => (
        <div className="min-w-0">
          <Link
            href={`/sales/orders/${row.id}`}
            className="font-mono text-xs font-semibold text-primary hover:underline"
          >
            {row.order_number}
          </Link>
          <div className="text-xs text-muted-foreground">v{row.version}</div>
        </div>
      ),
    },
    {
      key: "account",
      header: "Company",
      cell: (row) => (
        <span className="text-sm text-foreground">
          {accountMap.get(row.account_id) ?? row.account_id}
        </span>
      ),
    },
    {
      key: "status",
      header: "Order Status",
      cell: (row) => <SalesStatusBadge status={row.status} kind="order" />,
    },
    {
      key: "invoicing",
      header: "Invoicing",
      cell: (row) => (
        <SalesStatusBadge status={row.invoicing_status} kind="order" />
      ),
    },
    {
      key: "fulfillment",
      header: "Fulfillment",
      cell: (row) => (
        <SalesStatusBadge status={row.fulfillment_status} kind="order" />
      ),
    },
    {
      key: "grand_total",
      header: "Grand Total",
      align: "right",
      cell: (row) => (
        <span className="font-semibold tabular-nums">
          {formatMoney(row.grand_total, row.currency)}
        </span>
      ),
    },
    {
      key: "owner",
      header: "Owner",
      cell: (row) => (
        <span className="text-sm text-muted-foreground">
          {canListOwners
            ? memberName(owners, row.owner_membership_id)
            : row.owner_membership_id ?? "Unassigned"}
        </span>
      ),
    },
    {
      key: "actions",
      header: "Actions",
      align: "right",
      cell: (row) => (
        <Button asChild variant="outline" size="sm">
          <Link href={`/sales/orders/${row.id}`}>Open</Link>
        </Button>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs items={[{ label: "Sales" }, { label: "Sales Orders" }]} />
        }
        title="Sales Orders"
        description="Confirmed customer commitments, fulfillment readiness, and invoicing handoffs."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {canAssign && selectedIds.length > 0 ? (
              <Button
                type="button"
                variant="outline"
                onClick={() => setReassignOpen(true)}
              >
                <UserCheck className="h-4 w-4" aria-hidden="true" />
                <span>Reassign selected ({selectedIds.length})</span>
              </Button>
            ) : null}
            {canCreate ? (
              <Button asChild>
                <Link href="/sales/orders/new">
                  <Plus className="h-4 w-4" aria-hidden="true" />
                  <span>New sales order</span>
                </Link>
              </Button>
            ) : null}
          </div>
        }
      />

      <FilterToolbar label="Sales order filters">
        <div className="w-full min-w-[200px] sm:max-w-xs">
          <Label htmlFor="ord-search" className="sr-only">
            Search sales orders
          </Label>
          <SearchField
            id="ord-search"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setOffset(0);
            }}
            onClear={() => {
              setQ("");
              setOffset(0);
            }}
            placeholder="Search order number or notes..."
          />
        </div>

        <div className="w-full sm:w-40">
          <Label htmlFor="ord-status-filter" className="mb-1 block text-xs text-muted-foreground">
            Order status
          </Label>
          <Select
            id="ord-status-filter"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as "" | SalesOrderStatus);
              setOffset(0);
            }}
          >
            <option value="">All statuses</option>
            <option value="draft">Draft</option>
            <option value="confirmed">Confirmed</option>
            <option value="cancelled">Cancelled</option>
          </Select>
        </div>

        <div className="w-full sm:w-48">
          <Label htmlFor="ord-inv-filter" className="mb-1 block text-xs text-muted-foreground">
            Invoicing
          </Label>
          <Select
            id="ord-inv-filter"
            value={invoicingStatus}
            onChange={(e) => {
              setInvoicingStatus(e.target.value as "" | InvoicingStatus);
              setOffset(0);
            }}
          >
            <option value="">All invoicing states</option>
            <option value="not_ready">Not ready</option>
            <option value="ready_for_invoicing">Ready for invoicing</option>
            <option value="handed_off">Handed off</option>
            <option value="invoiced">Invoiced</option>
          </Select>
        </div>

        {canReadAll && canListOwners ? (
          <div className="w-full sm:w-44">
            <Label htmlFor="ord-owner-filter" className="mb-1 block text-xs text-muted-foreground">
              Owner
            </Label>
            <Select
              id="ord-owner-filter"
              value={ownerFilter}
              disabled={unassignedOnly}
              onChange={(e) => {
                setOwnerFilter(e.target.value);
                setOffset(0);
              }}
            >
              <option value="">All owners</option>
              {owners.map((owner) => (
                <option key={owner.id} value={owner.id}>
                  {owner.display_name}
                </option>
              ))}
            </Select>
          </div>
        ) : null}

        <label className="flex min-h-[44px] items-center gap-2 text-sm text-foreground sm:min-h-0">
          <input
            type="checkbox"
            checked={unassignedOnly}
            onChange={(e) => {
              setUnassignedOnly(e.target.checked);
              setOffset(0);
            }}
            className="h-4 w-4 rounded border-border-strong text-primary focus:ring-ring"
          />
          <span>Unassigned only</span>
        </label>
      </FilterToolbar>

      {currencySummaries.length > 0 ? (
        <section
          aria-label="Visible sales order totals by currency"
          className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-card px-4 py-2.5 text-xs shadow-card"
        >
          <span className="font-medium text-muted-foreground">
            Visible page totals (per currency):
          </span>
          {currencySummaries.map((bucket) => (
            <span
              key={bucket.currency}
              className="inline-flex items-center gap-1 rounded-md border border-border bg-surface-subtle px-2.5 py-1 font-semibold tabular-nums text-foreground"
            >
              <span>{formatMoney(bucket.totalAmount, bucket.currency)}</span>
              <span className="font-normal text-muted-foreground">
                ({bucket.count})
              </span>
            </span>
          ))}
        </section>
      ) : null}

      <SalesFeedback
        error={ordersQuery.error}
        onReload={() => void ordersQuery.refetch()}
      />

      {ordersQuery.isLoading ? (
        <div className="space-y-3 rounded-lg border border-border bg-card p-4 shadow-card">
          <p className="sr-only">Loading sales orders…</p>
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-8 w-full" />
        </div>
      ) : (
        <DataTable
          ariaLabel="Sales orders"
          columns={columns}
          rows={items}
          rowKey={(row) => row.id}
          emptyState={
            <EmptyState
              icon={<ClipboardCheck className="h-5 w-5" aria-hidden="true" />}
              title="No sales orders found"
              description="Convert an accepted quotation or create a direct sales order."
              action={
                canCreate ? (
                  <Button asChild>
                    <Link href="/sales/orders/new">
                      <Plus className="h-4 w-4" aria-hidden="true" />
                      <span>New sales order</span>
                    </Link>
                  </Button>
                ) : undefined
              }
            />
          }
          footer={
            total > 0 ? (
              <Pagination
                total={total}
                offset={offset}
                limit={PAGE_SIZE}
                visibleCount={items.length}
                itemLabel="orders"
                onOffsetChange={setOffset}
              />
            ) : null
          }
        />
      )}

      {canAssign ? (
        <SalesBulkReassignModal
          open={reassignOpen}
          onClose={() => setReassignOpen(false)}
          entityType="order"
          entityIds={selectedIds}
          onSuccess={() => setSelectedIds([])}
        />
      ) : null}
    </div>
  );
}

export default function SalesOrdersPage() {
  return (
    <SalesRouteGuard
      permissions={[SALES_PERMS.ORDERS_READ, SALES_PERMS.ORDERS_READ_ALL]}
      title="Sales Orders"
    >
      <SalesOrdersContent />
    </SalesRouteGuard>
  );
}
