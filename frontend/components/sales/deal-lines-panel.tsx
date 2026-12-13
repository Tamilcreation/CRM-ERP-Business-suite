"use client";

import { FileText, Lock, PackagePlus, Pencil, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import {
  SALES_PERMS,
  SalesFeedback,
  computeDecimalLineTotal,
  formatMoney,
} from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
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
  useAddDealLine,
  useDeleteDealLine,
  usePriceBooks,
  useProducts,
  useResolvePrice,
  useUpdateDealLine,
  type useDealLines,
} from "@/hooks/use-sales";
import type { Deal } from "@/services/deals";
import { parseSalesApiError, parseSalesFormError } from "@/services/sales";
import { toast } from "@/stores/toast-store";
import { SALES_LIMITS, type DealLine } from "@/types/sales";

interface DealLineModalProps {
  open: boolean;
  deal: Deal;
  dealVersion: number;
  editing: DealLine | null;
  onClose: () => void;
  onReload: () => void;
}

function DealLineModal({
  open,
  deal,
  dealVersion,
  editing,
  onClose,
  onReload,
}: DealLineModalProps) {
  const { hasPermission } = useAuth();
  const canReadProducts = hasPermission(SALES_PERMS.PRODUCTS_READ);
  const canReadPriceBooks = hasPermission(SALES_PERMS.PRICE_BOOKS_READ);
  const canResolvePricing = canReadProducts && canReadPriceBooks;
  const canOverridePrice = hasPermission(SALES_PERMS.QUOTATIONS_OVERRIDE_PRICE);

  const productsQuery = useProducts(
    { is_active: true, limit: 100, offset: 0 },
    Boolean(open && canReadProducts)
  );
  const booksQuery = usePriceBooks(
    { is_active: true, currency: deal.currency ?? undefined, limit: 100, offset: 0 },
    Boolean(open && canReadPriceBooks && deal.currency)
  );

  const addLine = useAddDealLine(deal.id);
  const updateLine = useUpdateDealLine(deal.id);

  const [productId, setProductId] = useState(editing?.product_id ?? "");
  const [priceBookId, setPriceBookId] = useState("");
  const [quantity, setQuantity] = useState(editing?.quantity ?? "1.0000");
  const [overrideUnitPrice, setOverrideUnitPrice] = useState(
    editing && canOverridePrice ? editing.unit_price : ""
  );
  const [discountPct, setDiscountPct] = useState(editing?.discount_pct ?? "0.00");
  const [description, setDescription] = useState(editing?.description ?? "");
  const [submitError, setSubmitError] = useState<unknown>(null);

  const currency = deal.currency ?? "USD";
  const resolvedQuery = useResolvePrice(
    productId && currency.length === 3
      ? {
          product_id: productId,
          currency,
          quantity: quantity.trim() || "1.0000",
          account_id: deal.account_id ?? null,
          price_book_id: priceBookId || null,
        }
      : null,
    Boolean(open && canResolvePricing && productId)
  );

  const pending = addLine.isPending || updateLine.isPending;
  const effectiveUnitPrice =
    (canOverridePrice && overrideUnitPrice.trim() !== ""
      ? overrideUnitPrice.trim()
      : resolvedQuery.data?.unit_price) ??
    editing?.unit_price ??
    null;
  const previewTotal =
    effectiveUnitPrice !== null
      ? computeDecimalLineTotal(quantity, effectiveUnitPrice, discountPct)
      : null;

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setSubmitError(null);
    const trimmedPrice = overrideUnitPrice.trim();

    try {
      if (editing) {
        await updateLine.mutateAsync({
          lineId: editing.id,
          payload: {
            deal_expected_version: dealVersion,
            product_id: productId.trim(),
            price_book_id: priceBookId ? priceBookId : null,
            description: description.trim() === "" ? null : description.trim(),
            quantity: quantity.trim(),
            unit_price: canOverridePrice
              ? trimmedPrice === ""
                ? null
                : trimmedPrice
              : undefined,
            discount_pct: discountPct.trim() || "0.00",
          },
        });
        toast({ title: "Updated deal line item.", variant: "success" });
      } else {
        await addLine.mutateAsync({
          deal_expected_version: dealVersion,
          product_id: productId.trim(),
          price_book_id: priceBookId ? priceBookId : null,
          description: description.trim() === "" ? null : description.trim(),
          quantity: quantity.trim(),
          unit_price:
            canOverridePrice && trimmedPrice !== "" ? trimmedPrice : null,
          discount_pct: discountPct.trim() || "0.00",
          currency,
        });
        toast({ title: "Added deal line item.", variant: "success" });
      }
      onClose();
    } catch (err) {
      setSubmitError(err);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={editing ? "Edit deal line" : "Add deal line"}
      description={`Lines use the deal currency (${currency}) and recalculate the opportunity total automatically.`}
      className="max-w-xl"
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        {submitError ? (
          <SalesFeedback
            error={submitError}
            onReload={() => {
              onReload();
              onClose();
            }}
          />
        ) : null}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1.5 sm:col-span-2">
            <Label htmlFor="deal-line-product">Product</Label>
            <Select
              id="deal-line-product"
              value={productId}
              onChange={(e) => setProductId(e.target.value)}
              required
            >
              <option value="">Select active product…</option>
              {(productsQuery.data?.items ?? []).map((product) => (
                <option key={product.id} value={product.id}>
                  {product.sku} — {product.name} ({product.currency})
                </option>
              ))}
            </Select>
          </div>

          {canReadPriceBooks ? (
            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="deal-line-book">Price book (optional)</Label>
              <Select
                id="deal-line-book"
                value={priceBookId}
                onChange={(e) => setPriceBookId(e.target.value)}
              >
                <option value="">Auto-resolve (Customer → Default → Product)</option>
                {(booksQuery.data?.items ?? []).map((book) => (
                  <option key={book.id} value={book.id}>
                    {book.name} ({book.code})
                  </option>
                ))}
              </Select>
            </div>
          ) : null}

          <div className="space-y-1.5">
            <Label htmlFor="deal-line-qty">Quantity</Label>
            <Input
              id="deal-line-qty"
              inputMode="decimal"
              value={quantity}
              onChange={(e) => setQuantity(e.target.value)}
              required
              placeholder="1.0000"
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="deal-line-discount">Discount %</Label>
            <Input
              id="deal-line-discount"
              inputMode="decimal"
              value={discountPct}
              onChange={(e) => setDiscountPct(e.target.value)}
              placeholder="0.00"
            />
            {resolvedQuery.data ? (
              <p className="text-xs text-muted-foreground">
                {resolvedQuery.data.max_discount_pct !== null
                  ? `Book limit: max ${resolvedQuery.data.max_discount_pct}%`
                  : "0% max discount without override permission"}
              </p>
            ) : null}
          </div>

          {canOverridePrice ? (
            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="deal-line-override-price">
                Override unit price ({currency})
              </Label>
              <Input
                id="deal-line-override-price"
                inputMode="decimal"
                value={overrideUnitPrice}
                onChange={(e) => setOverrideUnitPrice(e.target.value)}
                placeholder={
                  resolvedQuery.data
                    ? `Blank keeps resolved price (${resolvedQuery.data.unit_price})`
                    : "Optional unit price override"
                }
              />
            </div>
          ) : null}
        </div>

        {resolvedQuery.data ? (
          <div className="rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs text-muted-foreground">
            Resolved catalog price:{" "}
            <span className="font-semibold text-foreground tabular-nums">
              {formatMoney(resolvedQuery.data.unit_price, resolvedQuery.data.currency)}
            </span>{" "}
            <span>({resolvedQuery.data.source.replace(/_/g, " ")})</span>
            {previewTotal ? (
              <span className="ml-2">
                · Line preview:{" "}
                <strong className="text-foreground tabular-nums">
                  {formatMoney(previewTotal, currency)}
                </strong>
              </span>
            ) : null}
          </div>
        ) : resolvedQuery.error ? (
          <p className="text-xs text-destructive">
            {parseSalesFormError(resolvedQuery.error).summary}
          </p>
        ) : null}

        <div className="space-y-1.5">
          <Label htmlFor="deal-line-description">Line description</Label>
          <Input
            id="deal-line-description"
            maxLength={SALES_LIMITS.MAX_LINE_DESCRIPTION_LENGTH}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Optional description or scope note"
          />
        </div>

        <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-3">
          <Button type="button" variant="outline" onClick={onClose} disabled={pending}>
            Cancel
          </Button>
          <Button type="submit" disabled={pending}>
            {pending ? "Saving..." : editing ? "Save line" : "Add line"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

export interface DealLinesPanelProps {
  deal: Deal;
  dealLinesQuery: ReturnType<typeof useDealLines>;
  onReloadDeal: () => void;
}

export function DealLinesPanel({
  deal,
  dealLinesQuery,
  onReloadDeal,
}: DealLinesPanelProps) {
  const { hasPermission } = useAuth();
  const canMutate =
    !deal.closed_at &&
    hasPermission("crm:deals:update") &&
    hasPermission(SALES_PERMS.PRODUCTS_READ);
  const canCreateQuotation = hasPermission(SALES_PERMS.QUOTATIONS_CREATE);

  const deleteLine = useDeleteDealLine(deal.id);

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<DealLine | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<DealLine | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const collection = dealLinesQuery.data;
  const items = collection?.items ?? [];
  const dealVersion = collection?.deal_version ?? deal.version;
  const currency = collection?.currency ?? deal.currency ?? "USD";
  const syncedAmount = collection?.deal_amount ?? deal.amount ?? "0.00";
  const atLimit = items.length >= SALES_LIMITS.MAX_LINES_PER_DOCUMENT;

  const quotationHref = `/sales/quotations/new?${new URLSearchParams({
    dealId: deal.id,
    ...(deal.account_id ? { accountId: deal.account_id } : {}),
  }).toString()}`;

  async function handleConfirmDelete() {
    if (!deleteTarget) return;
    setDeleteError(null);
    try {
      await deleteLine.mutateAsync({
        lineId: deleteTarget.id,
        dealExpectedVersion: dealVersion,
      });
      toast({ title: "Removed deal line item.", variant: "success" });
      setDeleteTarget(null);
    } catch (err) {
      setDeleteError(parseSalesApiError(err));
    }
  }

  const columns: DataTableColumn<DealLine>[] = [
    {
      key: "line_number",
      header: "#",
      cell: (row) => <span className="tabular-nums text-muted-foreground">{row.line_number}</span>,
    },
    {
      key: "product",
      header: "Product",
      cell: (row) => (
        <div className="min-w-0">
          <div className="font-medium text-foreground">
            {row.product_name ?? row.product_id}
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            {row.product_sku ? <span className="font-mono">{row.product_sku}</span> : null}
            {row.description ? <span className="truncate">{row.description}</span> : null}
          </div>
        </div>
      ),
    },
    {
      key: "quantity",
      header: "Qty",
      align: "right",
      cell: (row) => <span className="tabular-nums">{row.quantity}</span>,
    },
    {
      key: "unit_price",
      header: "Unit price",
      align: "right",
      cell: (row) => (
        <span className="tabular-nums">{formatMoney(row.unit_price, row.currency)}</span>
      ),
    },
    {
      key: "discount_pct",
      header: "Discount",
      align: "right",
      cell: (row) => <span className="tabular-nums">{row.discount_pct}%</span>,
    },
    {
      key: "line_total",
      header: "Total",
      align: "right",
      cell: (row) => (
        <span className="font-semibold tabular-nums">
          {formatMoney(row.line_total, row.currency)}
        </span>
      ),
    },
    ...(canMutate
      ? [
          {
            key: "actions",
            header: "Actions",
            align: "right" as const,
            cell: (row: DealLine) => (
              <div className="inline-flex items-center justify-end gap-1">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setEditing(row);
                    setModalOpen(true);
                  }}
                  aria-label={`Edit line ${row.line_number}`}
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
                  aria-label={`Remove line ${row.line_number}`}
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
    <Card>
      <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <CardTitle>Deal line items</CardTitle>
            {items.length > 0 ? (
              <Badge variant="teal" className="gap-1">
                <Lock className="h-3 w-3" aria-hidden="true" />
                <span>Synced ({items.length})</span>
              </Badge>
            ) : null}
          </div>
          <CardDescription>
            Commercial catalog lines drive deal value automatically in {currency}.
          </CardDescription>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {canCreateQuotation ? (
            <Button asChild variant="outline" size="sm">
              <Link href={quotationHref}>
                <FileText className="h-4 w-4" aria-hidden="true" />
                <span>Create quotation</span>
              </Link>
            </Button>
          ) : null}
          {canMutate ? (
            <Button
              type="button"
              size="sm"
              disabled={atLimit}
              onClick={() => {
                setEditing(null);
                setModalOpen(true);
              }}
            >
              <PackagePlus className="h-4 w-4" aria-hidden="true" />
              <span>Add line item</span>
            </Button>
          ) : null}
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        <SalesFeedback
          error={dealLinesQuery.error}
          onReload={() => {
            onReloadDeal();
            void dealLinesQuery.refetch();
          }}
        />
        {deleteError ? (
          <div
            role="alert"
            className="rounded-md border border-danger-border bg-danger-subtle px-3 py-2 text-sm text-danger-subtle-foreground"
          >
            {deleteError}
          </div>
        ) : null}

        {items.length > 0 ? (
          <div className="flex items-center gap-2 rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs text-muted-foreground">
            <Lock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>
              Manual deal amount and currency edits are locked while active line items exist.
            </span>
          </div>
        ) : null}

        {dealLinesQuery.isLoading ? (
          <div className="space-y-2">
            <Skeleton className="h-8 w-full" />
            <Skeleton className="h-8 w-full" />
          </div>
        ) : (
          <DataTable
            ariaLabel="Deal line items"
            columns={columns}
            rows={items}
            rowKey={(row) => row.id}
            emptyState={
              <EmptyState
                title="No commercial line items"
                description={
                  deal.closed_at
                    ? "Closed deals do not allow line item edits."
                    : "Add catalog products to synchronize deal amount automatically."
                }
                action={
                  canMutate ? (
                    <Button
                      type="button"
                      size="sm"
                      onClick={() => {
                        setEditing(null);
                        setModalOpen(true);
                      }}
                    >
                      <PackagePlus className="h-4 w-4" aria-hidden="true" />
                      <span>Add line item</span>
                    </Button>
                  ) : undefined
                }
              />
            }
            footer={
              items.length > 0 ? (
                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border px-4 py-3 text-sm">
                  <span className="text-muted-foreground">
                    {items.length} active {items.length === 1 ? "line" : "lines"}
                  </span>
                  <span className="font-semibold tabular-nums text-foreground">
                    Synced deal total: {formatMoney(syncedAmount, currency)}
                  </span>
                </div>
              ) : null
            }
          />
        )}
      </CardContent>

      {modalOpen ? (
        <DealLineModal
          key={editing?.id ?? "new-deal-line"}
          open={modalOpen}
          deal={deal}
          dealVersion={dealVersion}
          editing={editing}
          onClose={() => {
            setModalOpen(false);
            setEditing(null);
          }}
          onReload={() => {
            onReloadDeal();
            void dealLinesQuery.refetch();
          }}
        />
      ) : null}

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => void handleConfirmDelete()}
        title="Remove deal line item"
        description={
          deleteTarget
            ? `Remove line #${deleteTarget.line_number} (${deleteTarget.product_name ?? deleteTarget.product_id}) and recalculate deal value?`
            : ""
        }
        confirmLabel="Remove line"
        variant="danger"
        loading={deleteLine.isPending}
      />
    </Card>
  );
}
