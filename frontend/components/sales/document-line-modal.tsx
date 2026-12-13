"use client";

import { useState, type FormEvent } from "react";

import {
  SALES_PERMS,
  SalesFeedback,
  computeDecimalLineTotal,
  formatMoney,
} from "@/components/sales/sales-helpers";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { useAuth } from "@/hooks/use-auth";
import { usePriceBooks, useProducts, useResolvePrice } from "@/hooks/use-sales";
import { parseSalesFormError } from "@/services/sales";
import { SALES_LIMITS } from "@/types/sales";

export interface DocumentLineFormValue {
  product_id: string;
  description: string | null;
  quantity: string;
  unit_price: string | null;
  discount_pct: string;
  price_book_id: string | null;
  product_label?: string;
}

export interface DocumentLineModalProps {
  open: boolean;
  onClose: () => void;
  title: string;
  currency: string;
  accountId?: string | null;
  defaultPriceBookId?: string | null;
  initial?: Partial<DocumentLineFormValue> | null;
  onSubmitLine: (value: DocumentLineFormValue) => Promise<void>;
  onReloadConflict?: () => void;
  pending?: boolean;
}

export function DocumentLineModal({
  open,
  onClose,
  title,
  currency,
  accountId = null,
  defaultPriceBookId = null,
  initial = null,
  onSubmitLine,
  onReloadConflict,
  pending = false,
}: DocumentLineModalProps) {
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
    {
      is_active: true,
      currency: currency.length === 3 ? currency : undefined,
      limit: 100,
      offset: 0,
    },
    Boolean(open && canReadPriceBooks && currency.length === 3)
  );

  const [productId, setProductId] = useState(initial?.product_id ?? "");
  const [priceBookId, setPriceBookId] = useState(
    initial?.price_book_id ?? defaultPriceBookId ?? ""
  );
  const [quantity, setQuantity] = useState(initial?.quantity ?? "1.0000");
  const [overrideUnitPrice, setOverrideUnitPrice] = useState(
    canOverridePrice && initial?.unit_price ? initial.unit_price : ""
  );
  const [discountPct, setDiscountPct] = useState(initial?.discount_pct ?? "0.00");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [submitError, setSubmitError] = useState<unknown>(null);

  const resolvedQuery = useResolvePrice(
    productId && currency.length === 3
      ? {
          product_id: productId,
          currency,
          quantity: quantity.trim() || "1.0000",
          account_id: accountId ?? null,
          price_book_id: priceBookId || null,
        }
      : null,
    Boolean(open && canResolvePricing && productId)
  );

  const selectedProduct = (productsQuery.data?.items ?? []).find(
    (p) => p.id === productId
  );

  const effectiveUnitPrice =
    (canOverridePrice && overrideUnitPrice.trim() !== ""
      ? overrideUnitPrice.trim()
      : resolvedQuery.data?.unit_price) ??
    initial?.unit_price ??
    null;

  const previewTotal =
    effectiveUnitPrice !== null
      ? computeDecimalLineTotal(quantity, effectiveUnitPrice, discountPct)
      : null;

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setSubmitError(null);
    const trimmedPrice = overrideUnitPrice.trim();
    const productLabel = selectedProduct
      ? `${selectedProduct.sku} — ${selectedProduct.name}`
      : initial?.product_label;

    try {
      await onSubmitLine({
        product_id: productId.trim(),
        price_book_id: priceBookId ? priceBookId : null,
        description: description.trim() === "" ? null : description.trim(),
        quantity: quantity.trim(),
        unit_price: canOverridePrice
          ? trimmedPrice === ""
            ? null
            : trimmedPrice
          : null,
        discount_pct: discountPct.trim() || "0.00",
        product_label: productLabel,
      });
      onClose();
    } catch (err) {
      setSubmitError(err);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      description={`Pricing resolves automatically in ${currency || "document currency"}.`}
      className="max-w-xl"
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        {submitError ? (
          <SalesFeedback
            error={submitError}
            onReload={
              onReloadConflict
                ? () => {
                    onReloadConflict();
                    onClose();
                  }
                : undefined
            }
          />
        ) : null}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1.5 sm:col-span-2">
            <Label htmlFor="doc-line-product">Product</Label>
            {canReadProducts ? (
              <Select
                id="doc-line-product"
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
            ) : (
              <Input
                id="doc-line-product"
                value={productId}
                onChange={(e) => setProductId(e.target.value)}
                required
                placeholder="Product UUID"
              />
            )}
          </div>

          {canReadPriceBooks ? (
            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="doc-line-book">Price book (optional)</Label>
              <Select
                id="doc-line-book"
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
            <Label htmlFor="doc-line-qty">Quantity</Label>
            <Input
              id="doc-line-qty"
              inputMode="decimal"
              value={quantity}
              onChange={(e) => setQuantity(e.target.value)}
              required
              placeholder="1.0000"
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="doc-line-discount">Discount %</Label>
            <Input
              id="doc-line-discount"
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
              <Label htmlFor="doc-line-override-price">
                Override unit price ({currency || "USD"})
              </Label>
              <Input
                id="doc-line-override-price"
                inputMode="decimal"
                value={overrideUnitPrice}
                onChange={(e) => setOverrideUnitPrice(e.target.value)}
                placeholder={
                  resolvedQuery.data
                    ? `Blank uses resolved (${resolvedQuery.data.unit_price})`
                    : "Optional manual unit price"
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
          <Label htmlFor="doc-line-description">Line description</Label>
          <Input
            id="doc-line-description"
            maxLength={SALES_LIMITS.MAX_LINE_DESCRIPTION_LENGTH}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Optional description or delivery note"
          />
        </div>

        <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-3">
          <Button type="button" variant="outline" onClick={onClose} disabled={pending}>
            Cancel
          </Button>
          <Button type="submit" disabled={pending}>
            {pending ? "Saving..." : "Save line"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
