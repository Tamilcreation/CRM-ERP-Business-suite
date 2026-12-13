"use client";

import { ArrowLeft, Pencil, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { PageHeader } from "@/components/layout/page-header";
import {
  SALES_PERMS,
  SalesFeedback,
  SalesStatusBadge,
  formatMoney,
} from "@/components/sales/sales-helpers";
import { SalesRouteGuard } from "@/components/sales/sales-route-guard";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import {
  useCreatePriceBookEntry,
  useDeletePriceBook,
  useDeletePriceBookEntry,
  usePriceBook,
  useProducts,
  useUpdatePriceBookEntry,
} from "@/hooks/use-sales";
import { parseSalesApiError, parseSalesFormError } from "@/services/sales";
import { toast } from "@/stores/toast-store";
import type { PriceBookDetail, PriceBookEntry } from "@/types/sales";

interface TierModalProps {
  open: boolean;
  book: PriceBookDetail;
  editing: PriceBookEntry | null;
  onClose: () => void;
}

function TierFormModal({ open, book, editing, onClose }: TierModalProps) {
  const { hasPermission } = useAuth();
  const canReadProducts = hasPermission(SALES_PERMS.PRODUCTS_READ);
  const productsQuery = useProducts(
    { is_active: true, limit: 100, offset: 0 },
    Boolean(open && !editing && canReadProducts)
  );

  const createEntry = useCreatePriceBookEntry(book.id);
  const updateEntry = useUpdatePriceBookEntry(book.id);

  const [productId, setProductId] = useState(editing?.product_id ?? "");
  const [minQuantity, setMinQuantity] = useState(editing?.min_quantity ?? "1.0000");
  const [unitPrice, setUnitPrice] = useState(editing?.unit_price ?? "0.0000");
  const [maxDiscountPct, setMaxDiscountPct] = useState(editing?.max_discount_pct ?? "");
  const [isActive, setIsActive] = useState(editing?.is_active ?? true);
  const [formError, setFormError] = useState<string | null>(null);

  const pending = createEntry.isPending || updateEntry.isPending;

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setFormError(null);
    const trimmedDiscount = maxDiscountPct.trim();

    try {
      if (editing) {
        await updateEntry.mutateAsync({
          entryId: editing.id,
          payload: {
            min_quantity: minQuantity.trim(),
            unit_price: unitPrice.trim(),
            max_discount_pct: trimmedDiscount === "" ? null : trimmedDiscount,
            is_active: isActive,
          },
        });
        toast({ title: "Updated pricing tier.", variant: "success" });
      } else {
        await createEntry.mutateAsync({
          product_id: productId.trim(),
          min_quantity: minQuantity.trim(),
          unit_price: unitPrice.trim(),
          max_discount_pct: trimmedDiscount === "" ? null : trimmedDiscount,
          is_active: isActive,
        });
        toast({ title: "Added pricing tier.", variant: "success" });
      }
      onClose();
    } catch (err) {
      setFormError(parseSalesFormError(err).summary);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={editing ? "Edit quantity tier" : "Add quantity tier"}
      description={`All entries inherit ${book.currency} from "${book.name}".`}
      className="max-w-lg"
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        {formError ? (
          <div
            role="alert"
            className="rounded-md border border-danger-border bg-danger-subtle px-3 py-2 text-sm text-danger-subtle-foreground"
          >
            {formError}
          </div>
        ) : null}

        {!editing ? (
          <div className="space-y-1.5">
            <Label htmlFor="tier-product">Product</Label>
            {canReadProducts ? (
              <Select
                id="tier-product"
                value={productId}
                onChange={(e) => setProductId(e.target.value)}
                required
              >
                <option value="">Select product…</option>
                {(productsQuery.data?.items ?? []).map((product) => (
                  <option key={product.id} value={product.id}>
                    {product.sku} — {product.name} ({product.currency})
                  </option>
                ))}
              </Select>
            ) : (
              <Input
                id="tier-product"
                value={productId}
                onChange={(e) => setProductId(e.target.value)}
                required
                placeholder="Product UUID"
              />
            )}
          </div>
        ) : (
          <div className="rounded-md border border-border bg-surface-subtle px-3 py-2 text-sm">
            <span className="text-muted-foreground">Product: </span>
            <span className="font-medium">
              {editing.product_sku ? `${editing.product_sku} — ` : ""}
              {editing.product_name ?? editing.product_id}
            </span>
          </div>
        )}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="tier-min-qty">Minimum quantity</Label>
            <Input
              id="tier-min-qty"
              inputMode="decimal"
              value={minQuantity}
              onChange={(e) => setMinQuantity(e.target.value)}
              required
              placeholder="1.0000"
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="tier-price">Unit price ({book.currency})</Label>
            <Input
              id="tier-price"
              inputMode="decimal"
              value={unitPrice}
              onChange={(e) => setUnitPrice(e.target.value)}
              required
              placeholder="0.0000"
            />
          </div>
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="tier-max-discount">Max discount % (optional)</Label>
          <Input
            id="tier-max-discount"
            inputMode="decimal"
            value={maxDiscountPct}
            onChange={(e) => setMaxDiscountPct(e.target.value)}
            placeholder="Blank = 0% without price override permission"
          />
        </div>

        <label className="flex min-h-[44px] items-center gap-2 text-sm sm:min-h-0">
          <input
            type="checkbox"
            checked={isActive}
            onChange={(e) => setIsActive(e.target.checked)}
            className="h-4 w-4 rounded border-border-strong text-primary focus:ring-ring"
          />
          <span>Tier active</span>
        </label>

        <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-3">
          <Button type="button" variant="outline" onClick={onClose} disabled={pending}>
            Cancel
          </Button>
          <Button type="submit" disabled={pending}>
            {pending ? "Saving..." : editing ? "Save tier" : "Add tier"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function PriceBookDetailContent() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const priceBookId = typeof params?.id === "string" ? params.id : "";
  const { hasPermission } = useAuth();
  const canManage = hasPermission(SALES_PERMS.PRICE_BOOKS_MANAGE);

  const bookQuery = usePriceBook(priceBookId, Boolean(priceBookId));
  const deleteBookMutation = useDeletePriceBook();
  const deleteEntryMutation = useDeletePriceBookEntry(priceBookId);

  const [tierModalOpen, setTierModalOpen] = useState(false);
  const [editingEntry, setEditingEntry] = useState<PriceBookEntry | null>(null);
  const [deleteBookOpen, setDeleteBookOpen] = useState(false);
  const [deleteEntryTarget, setDeleteEntryTarget] = useState<PriceBookEntry | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const book = bookQuery.data;

  async function confirmDeleteBook() {
    if (!book) return;
    setActionError(null);
    try {
      await deleteBookMutation.mutateAsync(book.id);
      toast({ title: `Deleted price book ${book.code}.`, variant: "success" });
      router.push("/sales/price-books");
    } catch (err) {
      setActionError(parseSalesApiError(err));
    }
  }

  async function confirmDeleteEntry() {
    if (!deleteEntryTarget) return;
    setActionError(null);
    try {
      await deleteEntryMutation.mutateAsync(deleteEntryTarget.id);
      toast({ title: "Removed quantity tier.", variant: "success" });
      setDeleteEntryTarget(null);
    } catch (err) {
      setActionError(parseSalesApiError(err));
    }
  }

  const columns: DataTableColumn<PriceBookEntry>[] = [
    {
      key: "product",
      header: "Product",
      cell: (row) => (
        <div className="min-w-0">
          <div className="font-medium text-foreground">
            {row.product_name ?? row.product_id}
          </div>
          {row.product_sku ? (
            <div className="font-mono text-xs text-muted-foreground">
              {row.product_sku}
            </div>
          ) : null}
        </div>
      ),
    },
    {
      key: "min_quantity",
      header: "Min Quantity",
      align: "right",
      cell: (row) => <span className="tabular-nums">{row.min_quantity}</span>,
    },
    {
      key: "unit_price",
      header: "Tier Price",
      align: "right",
      cell: (row) => (
        <span className="font-medium tabular-nums">
          {formatMoney(row.unit_price, book?.currency)}
        </span>
      ),
    },
    {
      key: "max_discount",
      header: "Max Discount",
      align: "right",
      cell: (row) => (
        <span className="tabular-nums text-muted-foreground">
          {row.max_discount_pct !== null ? `${row.max_discount_pct}%` : "0% (override only)"}
        </span>
      ),
    },
    {
      key: "status",
      header: "Status",
      cell: (row) => (
        <SalesStatusBadge status={row.is_active ? "active" : "inactive"} kind="active" />
      ),
    },
    ...(canManage
      ? [
          {
            key: "actions",
            header: "Actions",
            align: "right" as const,
            cell: (row: PriceBookEntry) => (
              <div className="inline-flex items-center justify-end gap-1.5">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setEditingEntry(row);
                    setTierModalOpen(true);
                  }}
                  aria-label={`Edit tier for ${row.product_name ?? row.product_id}`}
                >
                  <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setActionError(null);
                    setDeleteEntryTarget(row);
                  }}
                  aria-label={`Delete tier for ${row.product_name ?? row.product_id}`}
                >
                  <Trash2 className="h-3.5 w-3.5 text-destructive" aria-hidden="true" />
                </Button>
              </div>
            ),
          },
        ]
      : []),
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Sales" },
              { label: "Price Books", href: "/sales/price-books" },
              { label: book?.name ?? "Price Book" },
            ]}
          />
        }
        title={book?.name ?? "Price Book"}
        description={
          book
            ? `Code ${book.code} · Currency ${book.currency} · Version ${book.version}`
            : undefined
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button asChild variant="outline">
              <Link href="/sales/price-books">
                <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                <span>All price books</span>
              </Link>
            </Button>
            {book && canManage ? (
              <>
                <Button
                  type="button"
                  onClick={() => {
                    setEditingEntry(null);
                    setTierModalOpen(true);
                  }}
                >
                  <Plus className="h-4 w-4" aria-hidden="true" />
                  <span>Add quantity tier</span>
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setDeleteBookOpen(true)}
                >
                  <Trash2 className="h-4 w-4 text-destructive" aria-hidden="true" />
                  <span>Delete</span>
                </Button>
              </>
            ) : null}
          </div>
        }
      />

      <SalesFeedback
        error={bookQuery.error}
        onReload={() => void bookQuery.refetch()}
      />
      {actionError ? (
        <div
          role="alert"
          className="rounded-md border border-danger-border bg-danger-subtle px-3 py-2 text-sm text-danger-subtle-foreground"
        >
          {actionError}
        </div>
      ) : null}

      {bookQuery.isLoading ? (
        <Card>
          <CardHeader>
            <Skeleton className="h-5 w-48" />
          </CardHeader>
          <CardContent className="space-y-3">
            <Skeleton className="h-6 w-full" />
            <Skeleton className="h-24 w-full" />
          </CardContent>
        </Card>
      ) : null}

      {book ? (
        <>
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <CardTitle>Price book metadata</CardTitle>
                  <CardDescription>
                    All pricing tiers inside this book use {book.currency}.
                  </CardDescription>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {book.is_default ? <Badge variant="teal">Tenant default</Badge> : null}
                  <SalesStatusBadge
                    status={book.is_active ? "active" : "inactive"}
                    kind="active"
                  />
                </div>
              </div>
            </CardHeader>
            <CardContent className="grid grid-cols-1 gap-4 text-sm sm:grid-cols-4">
              <div>
                <div className="text-xs text-muted-foreground">Code</div>
                <div className="font-mono font-medium">{book.code}</div>
              </div>
              <div>
                <div className="text-xs text-muted-foreground">Book currency</div>
                <div className="font-semibold">{book.currency}</div>
              </div>
              <div>
                <div className="text-xs text-muted-foreground">Validity</div>
                <div className="tabular-nums">
                  {book.valid_from || book.valid_to
                    ? `${book.valid_from ?? "…"} → ${book.valid_to ?? "…"}`
                    : "Ongoing"}
                </div>
              </div>
              <div>
                <div className="text-xs text-muted-foreground">Version</div>
                <div className="tabular-nums">v{book.version}</div>
              </div>
            </CardContent>
          </Card>

          <DataTable
            ariaLabel="Quantity tiers"
            columns={columns}
            rows={book.entries}
            rowKey={(row) => row.id}
            emptyState={
              <EmptyState
                title="No quantity tiers configured"
                description="Add product quantity breaks so pricing resolution applies tiered rates."
                action={
                  canManage ? (
                    <Button
                      type="button"
                      onClick={() => {
                        setEditingEntry(null);
                        setTierModalOpen(true);
                      }}
                    >
                      <Plus className="h-4 w-4" aria-hidden="true" />
                      <span>Add quantity tier</span>
                    </Button>
                  ) : undefined
                }
              />
            }
          />

          {tierModalOpen ? (
            <TierFormModal
              key={editingEntry?.id ?? "new-tier"}
              open={tierModalOpen}
              book={book}
              editing={editingEntry}
              onClose={() => {
                setTierModalOpen(false);
                setEditingEntry(null);
              }}
            />
          ) : null}

          <ConfirmDialog
            open={deleteBookOpen}
            onClose={() => setDeleteBookOpen(false)}
            onConfirm={() => void confirmDeleteBook()}
            title="Delete price book"
            description={`Soft-delete "${book.name}" (${book.code})?`}
            confirmLabel="Delete price book"
            variant="danger"
            loading={deleteBookMutation.isPending}
          />

          <ConfirmDialog
            open={Boolean(deleteEntryTarget)}
            onClose={() => setDeleteEntryTarget(null)}
            onConfirm={() => void confirmDeleteEntry()}
            title="Remove quantity tier"
            description={
              deleteEntryTarget
                ? `Remove the min quantity ${deleteEntryTarget.min_quantity} tier for "${deleteEntryTarget.product_name ?? deleteEntryTarget.product_id}"?`
                : ""
            }
            confirmLabel="Remove tier"
            variant="danger"
            loading={deleteEntryMutation.isPending}
          />
        </>
      ) : null}
    </div>
  );
}

export default function PriceBookDetailPage() {
  return (
    <SalesRouteGuard
      permissions={[SALES_PERMS.PRICE_BOOKS_READ]}
      title="Price Book Detail"
    >
      <PriceBookDetailContent />
    </SalesRouteGuard>
  );
}
