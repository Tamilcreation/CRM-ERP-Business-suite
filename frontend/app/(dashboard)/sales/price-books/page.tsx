"use client";

import { BookOpen, Pencil, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import { PageHeader } from "@/components/layout/page-header";
import {
  SALES_PERMS,
  SalesFeedback,
  SalesStatusBadge,
  useIdempotencyIntent,
} from "@/components/sales/sales-helpers";
import { SalesRouteGuard } from "@/components/sales/sales-route-guard";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { DateInput } from "@/components/ui/date-input";
import { EmptyState } from "@/components/ui/empty-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Pagination } from "@/components/ui/pagination";
import { SearchField } from "@/components/ui/search-field";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import { useAccounts } from "@/hooks/use-crm";
import {
  useCreatePriceBook,
  useDeletePriceBook,
  usePriceBooks,
  useUpdatePriceBook,
} from "@/hooks/use-sales";
import { parseSalesApiError, parseSalesFormError } from "@/services/sales";
import { toast } from "@/stores/toast-store";
import type { PriceBook } from "@/types/sales";

const PAGE_SIZE = 25;

interface PriceBookModalProps {
  open: boolean;
  editing: PriceBook | null;
  onClose: () => void;
  onReloadConflict: () => void;
}

function PriceBookFormModal({
  open,
  editing,
  onClose,
  onReloadConflict,
}: PriceBookModalProps) {
  const { hasPermission } = useAuth();
  const canReadAccounts =
    hasPermission("crm:accounts:read") || hasPermission("crm:accounts:read_all");
  const accountsQuery = useAccounts(
    { limit: 100, offset: 0 },
    Boolean(open && !editing && canReadAccounts)
  );

  const createBook = useCreatePriceBook();
  const updateBook = useUpdatePriceBook(editing?.id ?? "");
  const idempotency = useIdempotencyIntent();

  const [name, setName] = useState(editing?.name ?? "");
  const [code, setCode] = useState(editing?.code ?? "");
  const [currency, setCurrency] = useState(editing?.currency ?? "USD");
  const [isDefault, setIsDefault] = useState(editing?.is_default ?? false);
  const [isActive, setIsActive] = useState(editing?.is_active ?? true);
  const [accountId, setAccountId] = useState(editing?.account_id ?? "");
  const [validFrom, setValidFrom] = useState(editing?.valid_from ?? "");
  const [validTo, setValidTo] = useState(editing?.valid_to ?? "");
  const [formError, setFormError] = useState<string | null>(null);
  const [conflictError, setConflictError] = useState<unknown>(null);

  const pending = createBook.isPending || updateBook.isPending;

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setFormError(null);
    setConflictError(null);

    try {
      if (editing) {
        await updateBook.mutateAsync({
          expected_version: editing.version,
          name: name.trim(),
          code: code.trim(),
          is_default: isDefault,
          is_active: isActive,
          valid_from: isDefault ? null : validFrom || null,
          valid_to: isDefault ? null : validTo || null,
        });
        toast({ title: `Updated price book ${code.trim()}.`, variant: "success" });
      } else {
        await createBook.mutateAsync({
          payload: {
            name: name.trim(),
            code: code.trim(),
            currency: currency.trim().toUpperCase(),
            is_default: isDefault,
            is_active: isActive,
            account_id: !isDefault && accountId ? accountId.trim() : null,
            valid_from: isDefault ? null : validFrom || null,
            valid_to: isDefault ? null : validTo || null,
          },
          idempotencyKey: idempotency.getKey(),
        });
        idempotency.resetKey();
        toast({ title: `Created price book ${code.trim()}.`, variant: "success" });
      }
      onClose();
    } catch (err) {
      setConflictError(err);
      setFormError(parseSalesFormError(err).summary);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={editing ? "Edit price book" : "New price book"}
      description={
        editing
          ? "Each price book enforces a single currency across all product quantity tiers."
          : "Create a tenant default book or a customer-specific price book."
      }
      className="max-w-xl"
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        {formError ? (
          <SalesFeedback
            error={conflictError ?? new Error(formError)}
            onReload={() => {
              onReloadConflict();
              onClose();
            }}
          />
        ) : null}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="pb-name">Name</Label>
            <Input
              id="pb-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              maxLength={120}
              required
              placeholder="Standard USD Price Book"
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="pb-code">Code</Label>
            <Input
              id="pb-code"
              value={code}
              onChange={(e) => setCode(e.target.value)}
              maxLength={48}
              required
              placeholder="STD_USD"
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="pb-currency">Currency (ISO 4217)</Label>
            <Input
              id="pb-currency"
              value={currency}
              onChange={(e) => setCurrency(e.target.value.toUpperCase())}
              maxLength={3}
              minLength={3}
              required
              disabled={Boolean(editing)}
              placeholder="USD"
            />
            {editing ? (
              <p className="text-xs text-muted-foreground">
                Book currency is immutable once created.
              </p>
            ) : null}
          </div>

          {!editing ? (
            <div className="space-y-1.5">
              <Label htmlFor="pb-account">Company (optional customer book)</Label>
              {canReadAccounts ? (
                <Select
                  id="pb-account"
                  value={isDefault ? "" : accountId}
                  onChange={(e) => setAccountId(e.target.value)}
                  disabled={isDefault}
                >
                  <option value="">General / All accounts</option>
                  {(accountsQuery.data?.items ?? []).map((acc) => (
                    <option key={acc.id} value={acc.id}>
                      {acc.name}
                    </option>
                  ))}
                </Select>
              ) : (
                <Input
                  id="pb-account"
                  value={isDefault ? "" : accountId}
                  onChange={(e) => setAccountId(e.target.value)}
                  disabled={isDefault}
                  placeholder="Optional Account UUID"
                />
              )}
            </div>
          ) : null}

          <div className="space-y-1.5">
            <Label htmlFor="pb-valid-from">Valid from</Label>
            <DateInput
              id="pb-valid-from"
              value={isDefault ? "" : validFrom}
              onChange={(e) => setValidFrom(e.target.value)}
              disabled={isDefault}
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="pb-valid-to">Valid to</Label>
            <DateInput
              id="pb-valid-to"
              value={isDefault ? "" : validTo}
              onChange={(e) => setValidTo(e.target.value)}
              disabled={isDefault}
            />
          </div>
        </div>

        <div className="flex flex-wrap gap-6">
          <label className="flex min-h-[44px] items-center gap-2 text-sm sm:min-h-0">
            <input
              type="checkbox"
              checked={isDefault}
              onChange={(e) => {
                const checked = e.target.checked;
                setIsDefault(checked);
                if (checked) {
                  setAccountId("");
                  setValidFrom("");
                  setValidTo("");
                }
              }}
              className="h-4 w-4 rounded border-border-strong text-primary focus:ring-ring"
            />
            <span>Tenant default for this currency</span>
          </label>

          <label className="flex min-h-[44px] items-center gap-2 text-sm sm:min-h-0">
            <input
              type="checkbox"
              checked={isActive}
              onChange={(e) => setIsActive(e.target.checked)}
              className="h-4 w-4 rounded border-border-strong text-primary focus:ring-ring"
            />
            <span>Active</span>
          </label>
        </div>

        <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-3">
          <Button type="button" variant="outline" onClick={onClose} disabled={pending}>
            Cancel
          </Button>
          <Button type="submit" disabled={pending}>
            {pending ? "Saving..." : editing ? "Save price book" : "Create price book"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function PriceBooksContent() {
  const { hasPermission } = useAuth();
  const canManage = hasPermission(SALES_PERMS.PRICE_BOOKS_MANAGE);
  const canReadAccounts =
    hasPermission("crm:accounts:read") || hasPermission("crm:accounts:read_all");

  const [q, setQ] = useState("");
  const [currency, setCurrency] = useState("");
  const [defaultFilter, setDefaultFilter] = useState<"" | "default" | "non-default">("");
  const [activeFilter, setActiveFilter] = useState<"" | "active" | "inactive">("");
  const [offset, setOffset] = useState(0);

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<PriceBook | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<PriceBook | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const booksQuery = usePriceBooks({
    q: q.trim() || undefined,
    currency: currency.trim().length === 3 ? currency.trim().toUpperCase() : undefined,
    is_default:
      defaultFilter === "" ? undefined : defaultFilter === "default",
    is_active:
      activeFilter === "" ? undefined : activeFilter === "active",
    limit: PAGE_SIZE,
    offset,
  });

  const accountsQuery = useAccounts({ limit: 100, offset: 0 }, canReadAccounts);
  const accountMap = new Map(
    (accountsQuery.data?.items ?? []).map((a) => [a.id, a.name])
  );

  const deleteMutation = useDeletePriceBook();

  const items = booksQuery.data?.items ?? [];
  const total = booksQuery.data?.meta.total ?? 0;

  async function confirmDelete() {
    if (!deleteTarget) return;
    setDeleteError(null);
    try {
      await deleteMutation.mutateAsync(deleteTarget.id);
      toast({ title: `Deleted price book ${deleteTarget.code}.`, variant: "success" });
      setDeleteTarget(null);
    } catch (err) {
      setDeleteError(parseSalesApiError(err));
    }
  }

  const columns: DataTableColumn<PriceBook>[] = [
    {
      key: "name",
      header: "Price Book",
      cell: (row) => (
        <div className="min-w-0">
          <Link
            href={`/sales/price-books/${row.id}`}
            className="font-medium text-primary hover:underline"
          >
            {row.name}
          </Link>
          <div className="font-mono text-xs text-muted-foreground">{row.code}</div>
        </div>
      ),
    },
    {
      key: "currency",
      header: "Currency",
      cell: (row) => <span className="font-medium">{row.currency}</span>,
    },
    {
      key: "scope",
      header: "Scope",
      cell: (row) => {
        if (row.is_default) {
          return <Badge variant="teal">Tenant default</Badge>;
        }
        if (row.account_id) {
          return (
            <span className="text-sm text-foreground">
              {accountMap.get(row.account_id) ?? row.account_id}
            </span>
          );
        }
        return <span className="text-muted-foreground">General</span>;
      },
    },
    {
      key: "validity",
      header: "Validity",
      cell: (row) =>
        row.valid_from || row.valid_to ? (
          <span className="tabular-nums text-xs text-muted-foreground">
            {row.valid_from ?? "…"} → {row.valid_to ?? "…"}
          </span>
        ) : (
          <span className="text-xs text-muted-foreground">Ongoing</span>
        ),
    },
    {
      key: "status",
      header: "Status",
      cell: (row) => (
        <SalesStatusBadge status={row.is_active ? "active" : "inactive"} kind="active" />
      ),
    },
    {
      key: "actions",
      header: "Actions",
      align: "right",
      cell: (row) => (
        <div className="inline-flex items-center justify-end gap-1.5">
          <Button asChild variant="outline" size="sm">
            <Link href={`/sales/price-books/${row.id}`}>Tiers</Link>
          </Button>
          {canManage ? (
            <>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => {
                  setEditing(row);
                  setModalOpen(true);
                }}
                aria-label={`Edit ${row.name}`}
              >
                <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => {
                  setDeleteError(null);
                  setDeleteTarget(row);
                }}
                aria-label={`Delete ${row.name}`}
              >
                <Trash2 className="h-3.5 w-3.5 text-destructive" aria-hidden="true" />
              </Button>
            </>
          ) : null}
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs items={[{ label: "Sales" }, { label: "Price Books" }]} />
        }
        title="Price Books"
        description="Single-currency pricing books with quantity break tiers and customer overrides."
        actions={
          canManage ? (
            <Button
              type="button"
              onClick={() => {
                setEditing(null);
                setModalOpen(true);
              }}
            >
              <Plus className="h-4 w-4" aria-hidden="true" />
              <span>New price book</span>
            </Button>
          ) : undefined
        }
      />

      <FilterToolbar label="Price book filters">
        <div className="w-full min-w-[200px] sm:max-w-xs">
          <Label htmlFor="pb-search" className="sr-only">
            Search price books
          </Label>
          <SearchField
            id="pb-search"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setOffset(0);
            }}
            onClear={() => {
              setQ("");
              setOffset(0);
            }}
            placeholder="Search price book name or code..."
          />
        </div>

        <div className="w-full sm:w-32">
          <Label htmlFor="pb-currency-filter" className="mb-1 block text-xs text-muted-foreground">
            Currency
          </Label>
          <Input
            id="pb-currency-filter"
            value={currency}
            maxLength={3}
            onChange={(e) => {
              setCurrency(e.target.value.toUpperCase());
              setOffset(0);
            }}
            placeholder="All (USD)"
          />
        </div>

        <div className="w-full sm:w-44">
          <Label htmlFor="pb-scope-filter" className="mb-1 block text-xs text-muted-foreground">
            Scope
          </Label>
          <Select
            id="pb-scope-filter"
            value={defaultFilter}
            onChange={(e) => {
              const val = e.target.value;
              setDefaultFilter(
                val === "default" || val === "non-default" ? val : ""
              );
              setOffset(0);
            }}
          >
            <option value="">All books</option>
            <option value="default">Tenant defaults</option>
            <option value="non-default">Non-default / Customer</option>
          </Select>
        </div>

        <div className="w-full sm:w-40">
          <Label htmlFor="pb-status-filter" className="mb-1 block text-xs text-muted-foreground">
            Status
          </Label>
          <Select
            id="pb-status-filter"
            value={activeFilter}
            onChange={(e) => {
              const val = e.target.value;
              setActiveFilter(
                val === "active" || val === "inactive" ? val : ""
              );
              setOffset(0);
            }}
          >
            <option value="">All statuses</option>
            <option value="active">Active</option>
            <option value="inactive">Inactive</option>
          </Select>
        </div>
      </FilterToolbar>

      <SalesFeedback
        error={booksQuery.error}
        onReload={() => void booksQuery.refetch()}
      />
      {deleteError ? (
        <div
          role="alert"
          className="rounded-md border border-danger-border bg-danger-subtle px-3 py-2 text-sm text-danger-subtle-foreground"
        >
          {deleteError}
        </div>
      ) : null}

      {booksQuery.isLoading ? (
        <div className="space-y-3 rounded-lg border border-border bg-card p-4 shadow-card">
          <p className="sr-only">Loading price books…</p>
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-8 w-full" />
        </div>
      ) : (
        <DataTable
          ariaLabel="Price books"
          columns={columns}
          rows={items}
          rowKey={(row) => row.id}
          emptyState={
            <EmptyState
              icon={<BookOpen className="h-5 w-5" aria-hidden="true" />}
              title="No price books found"
              description="Define default currency price books or customer-specific rate cards."
              action={
                canManage ? (
                  <Button
                    type="button"
                    onClick={() => {
                      setEditing(null);
                      setModalOpen(true);
                    }}
                  >
                    <Plus className="h-4 w-4" aria-hidden="true" />
                    <span>New price book</span>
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
                itemLabel="price books"
                onOffsetChange={setOffset}
              />
            ) : null
          }
        />
      )}

      {modalOpen ? (
        <PriceBookFormModal
          key={editing?.id ?? "new"}
          open={modalOpen}
          editing={editing}
          onClose={() => {
            setModalOpen(false);
            setEditing(null);
          }}
          onReloadConflict={() => void booksQuery.refetch()}
        />
      ) : null}

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => void confirmDelete()}
        title="Delete price book"
        description={
          deleteTarget
            ? `Soft-delete "${deleteTarget.name}" (${deleteTarget.code})?`
            : ""
        }
        confirmLabel="Delete price book"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </div>
  );
}

export default function PriceBooksPage() {
  return (
    <SalesRouteGuard permissions={[SALES_PERMS.PRICE_BOOKS_READ]} title="Price Books">
      <PriceBooksContent />
    </SalesRouteGuard>
  );
}
