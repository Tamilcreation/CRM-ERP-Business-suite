"use client";

import { FileText, Plus, UserCheck } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { PageHeader } from "@/components/layout/page-header";
import { canReadCrmOwners, memberName } from "@/components/crm/work-display";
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
import { useQuotations } from "@/hooks/use-sales";
import type { Quotation, QuotationStatus } from "@/types/sales";

const PAGE_SIZE = 25;

const QUOTATION_STATUS_OPTIONS: Array<{ value: "" | QuotationStatus; label: string }> = [
  { value: "", label: "All statuses" },
  { value: "draft", label: "Draft" },
  { value: "sent", label: "Sent" },
  { value: "accepted", label: "Accepted" },
  { value: "rejected", label: "Rejected" },
  { value: "expired", label: "Expired" },
  { value: "cancelled", label: "Cancelled" },
];

function QuotationsContent() {
  const { hasPermission } = useAuth();
  const canCreate = hasPermission(SALES_PERMS.QUOTATIONS_CREATE);
  const canAssign = hasPermission(SALES_PERMS.QUOTATIONS_ASSIGN);
  const canReadAll = hasPermission(SALES_PERMS.QUOTATIONS_READ_ALL);
  const canListOwners = canReadCrmOwners(hasPermission);
  const canReadAccounts =
    hasPermission("crm:accounts:read") || hasPermission("crm:accounts:read_all");

  const [q, setQ] = useState("");
  const [status, setStatus] = useState<"" | QuotationStatus>("");
  const [ownerFilter, setOwnerFilter] = useState("");
  const [unassignedOnly, setUnassignedOnly] = useState(false);
  const [offset, setOffset] = useState(0);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [reassignOpen, setReassignOpen] = useState(false);

  const quotationsQuery = useQuotations({
    q: q.trim() || undefined,
    status: status || undefined,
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

  const items = quotationsQuery.data?.items ?? [];
  const total = quotationsQuery.data?.meta.total ?? 0;
  const currencySummaries = groupTotalsByCurrency(
    items.map((row) => ({ currency: row.currency, amount: row.grand_total }))
  );

  function toggleSelected(id: string) {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  }

  const columns: DataTableColumn<Quotation>[] = [
    ...(canAssign
      ? [
          {
            key: "select",
            header: "Select",
            cell: (row: Quotation) => (
              <input
                type="checkbox"
                checked={selectedIds.includes(row.id)}
                onChange={() => toggleSelected(row.id)}
                aria-label={`Select quotation ${row.quote_number}`}
                className="h-4 w-4 rounded border-border-strong text-primary focus:ring-ring"
              />
            ),
          },
        ]
      : []),
    {
      key: "quote_number",
      header: "Quote #",
      cell: (row) => (
        <div className="min-w-0">
          <Link
            href={`/sales/quotations/${row.id}`}
            className="font-mono text-xs font-semibold text-primary hover:underline"
          >
            {row.quote_number}
          </Link>
          <div className="text-xs text-muted-foreground">
            Rev v{row.current_version_number}
          </div>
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
      header: "Status",
      cell: (row) => <SalesStatusBadge status={row.status} kind="quotation" />,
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
      key: "valid_until",
      header: "Valid Until",
      cell: (row) => (
        <span className="tabular-nums text-xs text-muted-foreground">
          {row.valid_until ?? "Not set"}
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
          <Link href={`/sales/quotations/${row.id}`}>Open</Link>
        </Button>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs items={[{ label: "Sales" }, { label: "Quotations" }]} />
        }
        title="Quotations"
        description="Versioned commercial proposals linked to deals and accounts."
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
                <Link href="/sales/quotations/new">
                  <Plus className="h-4 w-4" aria-hidden="true" />
                  <span>New quotation</span>
                </Link>
              </Button>
            ) : null}
          </div>
        }
      />

      <FilterToolbar label="Quotation filters">
        <div className="w-full min-w-[200px] sm:max-w-xs">
          <Label htmlFor="quo-search" className="sr-only">
            Search quotations
          </Label>
          <SearchField
            id="quo-search"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setOffset(0);
            }}
            onClear={() => {
              setQ("");
              setOffset(0);
            }}
            placeholder="Search quote number or notes..."
          />
        </div>

        <div className="w-full sm:w-44">
          <Label htmlFor="quo-status-filter" className="mb-1 block text-xs text-muted-foreground">
            Status
          </Label>
          <Select
            id="quo-status-filter"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as "" | QuotationStatus);
              setOffset(0);
            }}
          >
            {QUOTATION_STATUS_OPTIONS.map((opt) => (
              <option key={opt.label} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </Select>
        </div>

        {canReadAll && canListOwners ? (
          <div className="w-full sm:w-48">
            <Label htmlFor="quo-owner-filter" className="mb-1 block text-xs text-muted-foreground">
              Owner
            </Label>
            <Select
              id="quo-owner-filter"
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
          aria-label="Visible quotation totals by currency"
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
        error={quotationsQuery.error}
        onReload={() => void quotationsQuery.refetch()}
      />

      {quotationsQuery.isLoading ? (
        <div className="space-y-3 rounded-lg border border-border bg-card p-4 shadow-card">
          <p className="sr-only">Loading quotations…</p>
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-8 w-full" />
        </div>
      ) : (
        <DataTable
          ariaLabel="Quotations"
          columns={columns}
          rows={items}
          rowKey={(row) => row.id}
          emptyState={
            <EmptyState
              icon={<FileText className="h-5 w-5" aria-hidden="true" />}
              title="No quotations found"
              description="Create a quotation from an open deal or directly for a customer account."
              action={
                canCreate ? (
                  <Button asChild>
                    <Link href="/sales/quotations/new">
                      <Plus className="h-4 w-4" aria-hidden="true" />
                      <span>New quotation</span>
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
                itemLabel="quotations"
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
          entityType="quotation"
          entityIds={selectedIds}
          onSuccess={() => setSelectedIds([])}
        />
      ) : null}
    </div>
  );
}

export default function QuotationsPage() {
  return (
    <SalesRouteGuard
      permissions={[SALES_PERMS.QUOTATIONS_READ, SALES_PERMS.QUOTATIONS_READ_ALL]}
      title="Quotations"
    >
      <QuotationsContent />
    </SalesRouteGuard>
  );
}
