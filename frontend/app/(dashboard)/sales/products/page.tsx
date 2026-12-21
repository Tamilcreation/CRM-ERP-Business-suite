"use client";

import { Package, Pencil, Plus, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";

import { AR_PERMS } from "@/components/finance/ar-helpers";
import { PageHeader } from "@/components/layout/page-header";
import {
  SALES_PERMS,
  SalesFeedback,
  SalesStatusBadge,
  formatMoney,
  useIdempotencyIntent,
} from "@/components/sales/sales-helpers";
import { SalesRouteGuard } from "@/components/sales/sales-route-guard";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Pagination } from "@/components/ui/pagination";
import { SearchField } from "@/components/ui/search-field";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useTaxRates } from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import {
  useCreateProduct,
  useDeleteProduct,
  useProducts,
  useUpdateProduct,
} from "@/hooks/use-sales";
import { parseSalesApiError, parseSalesFormError } from "@/services/sales";
import { toast } from "@/stores/toast-store";
import type { ProductType, SalesProduct } from "@/types/sales";

const PAGE_SIZE = 25;

interface ProductFormModalProps {
  open: boolean;
  editing: SalesProduct | null;
  onClose: () => void;
}

function ProductFormModal({ open, editing, onClose }: ProductFormModalProps) {
  const createProduct = useCreateProduct();
  const updateProduct = useUpdateProduct(editing?.id ?? "");
  const idempotency = useIdempotencyIntent();

  const [sku, setSku] = useState(editing?.sku ?? "");
  const [name, setName] = useState(editing?.name ?? "");
  const [productType, setProductType] = useState<ProductType>(
    editing?.product_type === "service" ? "service" : "good"
  );
  const [unitOfMeasure, setUnitOfMeasure] = useState(editing?.unit_of_measure ?? "unit");
  const [defaultUnitPrice, setDefaultUnitPrice] = useState(editing?.default_unit_price ?? "0.0000");
  const [currency, setCurrency] = useState(editing?.currency ?? "USD");
  const [description, setDescription] = useState(editing?.description ?? "");
  const [hsnSacCode, setHsnSacCode] = useState(editing?.hsn_sac_code ?? "");
  const [defaultTaxRateId, setDefaultTaxRateId] = useState(
    editing?.default_tax_rate_id ?? ""
  );
  const [isActive, setIsActive] = useState(editing?.is_active ?? true);
  const { hasPermission } = useAuth();
  const canReadTaxes = hasPermission(AR_PERMS.TAXES_READ);
  const taxRatesQuery = useTaxRates({ is_active: true, limit: 200 }, canReadTaxes);
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  const pending = createProduct.isPending || updateProduct.isPending;

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setFormError(null);
    setFieldErrors({});

    try {
      if (editing) {
        await updateProduct.mutateAsync({
          sku: sku.trim(),
          name: name.trim(),
          product_type: productType,
          unit_of_measure: unitOfMeasure.trim(),
          default_unit_price: defaultUnitPrice.trim(),
          currency: currency.trim().toUpperCase(),
          description: description.trim() === "" ? null : description.trim(),
          hsn_sac_code: hsnSacCode.trim() === "" ? null : hsnSacCode.trim(),
          default_tax_rate_id: canReadTaxes
            ? defaultTaxRateId || null
            : editing.default_tax_rate_id ?? null,
          is_active: isActive,
        });
        toast({ title: `Updated product ${sku.trim()}.`, variant: "success" });
      } else {
        await createProduct.mutateAsync({
          payload: {
            sku: sku.trim(),
            name: name.trim(),
            product_type: productType,
            unit_of_measure: unitOfMeasure.trim(),
            default_unit_price: defaultUnitPrice.trim(),
            currency: currency.trim().toUpperCase(),
            description: description.trim() === "" ? null : description.trim(),
            hsn_sac_code: hsnSacCode.trim() === "" ? null : hsnSacCode.trim(),
            default_tax_rate_id: canReadTaxes ? defaultTaxRateId || null : null,
            is_active: isActive,
          },
          idempotencyKey: idempotency.getKey(),
        });
        idempotency.resetKey();
        toast({ title: `Created product ${sku.trim()}.`, variant: "success" });
      }
      onClose();
    } catch (err) {
      const parsed = parseSalesFormError(err);
      setFormError(parsed.summary);
      setFieldErrors(parsed.fieldErrors);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={editing ? "Edit product" : "New product"}
      description={
        editing
          ? "Update catalog metadata, unit of measure, and default pricing."
          : "Add a good or service to the tenant catalog."
      }
      className="max-w-xl"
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

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="prod-sku">SKU</Label>
            <Input
              id="prod-sku"
              value={sku}
              onChange={(e) => setSku(e.target.value)}
              maxLength={64}
              required
              aria-invalid={Boolean(fieldErrors.sku)}
              placeholder="SKU-100"
            />
            {fieldErrors.sku ? (
              <p className="text-xs text-destructive">{fieldErrors.sku}</p>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="prod-name">Product name</Label>
            <Input
              id="prod-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              maxLength={160}
              required
              aria-invalid={Boolean(fieldErrors.name)}
              placeholder="Enterprise License"
            />
            {fieldErrors.name ? (
              <p className="text-xs text-destructive">{fieldErrors.name}</p>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="prod-type">Type</Label>
            <Select
              id="prod-type"
              value={productType}
              onChange={(e) =>
                setProductType(e.target.value === "service" ? "service" : "good")
              }
            >
              <option value="good">Good</option>
              <option value="service">Service</option>
            </Select>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="prod-uom">Unit of measure</Label>
            <Input
              id="prod-uom"
              value={unitOfMeasure}
              onChange={(e) => setUnitOfMeasure(e.target.value)}
              maxLength={24}
              required
              aria-invalid={Boolean(fieldErrors.unit_of_measure)}
              placeholder="unit"
            />
            {fieldErrors.unit_of_measure ? (
              <p className="text-xs text-destructive">{fieldErrors.unit_of_measure}</p>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="prod-price">Default unit price</Label>
            <Input
              id="prod-price"
              type="text"
              inputMode="decimal"
              value={defaultUnitPrice}
              onChange={(e) => setDefaultUnitPrice(e.target.value)}
              required
              aria-invalid={Boolean(fieldErrors.default_unit_price)}
              placeholder="0.0000"
            />
            {fieldErrors.default_unit_price ? (
              <p className="text-xs text-destructive">{fieldErrors.default_unit_price}</p>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="prod-currency">Currency (ISO 4217)</Label>
            <Input
              id="prod-currency"
              value={currency}
              onChange={(e) => setCurrency(e.target.value.toUpperCase())}
              maxLength={3}
              minLength={3}
              required
              aria-invalid={Boolean(fieldErrors.currency)}
              placeholder="USD"
            />
            {fieldErrors.currency ? (
              <p className="text-xs text-destructive">{fieldErrors.currency}</p>
            ) : null}
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="prod-hsn">HSN / SAC Code (4–8 digits)</Label>
            <Input
              id="prod-hsn"
              inputMode="numeric"
              maxLength={8}
              value={hsnSacCode}
              onChange={(e) => setHsnSacCode(e.target.value.replace(/[^0-9]/g, ""))}
              placeholder={productType === "service" ? "998314" : "847130"}
              aria-invalid={Boolean(fieldErrors.hsn_sac_code)}
            />
            {fieldErrors.hsn_sac_code ? (
              <p className="text-xs text-destructive">{fieldErrors.hsn_sac_code}</p>
            ) : null}
          </div>

          {canReadTaxes ? (
            <div className="space-y-1.5">
              <Label htmlFor="prod-tax-rate">Default Tax / GST Rate</Label>
              <Select
                id="prod-tax-rate"
                value={defaultTaxRateId}
                onChange={(e) => setDefaultTaxRateId(e.target.value)}
              >
                <option value="">None / choose on invoice</option>
                {(taxRatesQuery.data?.items ?? []).map((rate) => (
                  <option key={rate.id} value={rate.id}>
                    {rate.code} — {rate.name} ({rate.rate_pct}%)
                  </option>
                ))}
              </Select>
            </div>
          ) : null}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="prod-description">Description</Label>
          <textarea
            id="prod-description"
            rows={3}
            maxLength={10000}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            className="w-full rounded-md border border-border-strong bg-surface px-3 py-2 text-sm text-foreground shadow-card placeholder:text-muted-foreground focus-visible:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            placeholder="Optional commercial notes or SKU specification"
          />
        </div>

        <label className="flex min-h-[44px] items-center gap-2 text-sm text-foreground sm:min-h-0">
          <input
            type="checkbox"
            checked={isActive}
            onChange={(e) => setIsActive(e.target.checked)}
            className="h-4 w-4 rounded border-border-strong text-primary focus:ring-ring"
          />
          <span>Active in catalog</span>
        </label>

        <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-3">
          <Button type="button" variant="outline" onClick={onClose} disabled={pending}>
            Cancel
          </Button>
          <Button type="submit" disabled={pending}>
            {pending ? "Saving..." : editing ? "Save product" : "Create product"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function ProductsContent() {
  const { hasPermission } = useAuth();
  const canManage = hasPermission(SALES_PERMS.PRODUCTS_MANAGE);

  const [q, setQ] = useState("");
  const [productType, setProductType] = useState<"" | ProductType>("");
  const [activeFilter, setActiveFilter] = useState<"" | "active" | "inactive">("");
  const [currencyFilter, setCurrencyFilter] = useState("");
  const [offset, setOffset] = useState(0);

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<SalesProduct | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<SalesProduct | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const productsQuery = useProducts({
    q: q.trim() || undefined,
    product_type: productType || undefined,
    is_active:
      activeFilter === "" ? undefined : activeFilter === "active",
    currency: currencyFilter.trim().length === 3 ? currencyFilter.trim().toUpperCase() : undefined,
    limit: PAGE_SIZE,
    offset,
  });

  const deleteMutation = useDeleteProduct();

  const items = productsQuery.data?.items ?? [];
  const total = productsQuery.data?.meta.total ?? 0;

  async function confirmDelete() {
    if (!deleteTarget) return;
    setDeleteError(null);
    try {
      await deleteMutation.mutateAsync(deleteTarget.id);
      toast({ title: `Deleted product ${deleteTarget.sku}.`, variant: "success" });
      setDeleteTarget(null);
    } catch (err) {
      setDeleteError(parseSalesApiError(err));
    }
  }

  const columns: DataTableColumn<SalesProduct>[] = [
    {
      key: "sku",
      header: "SKU",
      cell: (row) => <span className="font-mono text-xs font-medium">{row.sku}</span>,
    },
    {
      key: "name",
      header: "Product",
      cell: (row) => (
        <div className="min-w-0">
          <div className="font-medium text-foreground">{row.name}</div>
          {row.description ? (
            <div className="max-w-xs truncate text-xs text-muted-foreground">
              {row.description}
            </div>
          ) : null}
        </div>
      ),
    },
    {
      key: "type",
      header: "Type",
      cell: (row) => (
        <span className="capitalize text-muted-foreground">{row.product_type}</span>
      ),
    },
    {
      key: "uom",
      header: "UoM",
      cell: (row) => <span className="text-muted-foreground">{row.unit_of_measure}</span>,
    },
    {
      key: "default_price",
      header: "Default Price",
      align: "right",
      cell: (row) => (
        <span className="font-medium tabular-nums">
          {formatMoney(row.default_unit_price, row.currency)}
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
            cell: (row: SalesProduct) => (
              <div className="inline-flex items-center justify-end gap-1.5">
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
                  <span>Edit</span>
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
          <Breadcrumbs items={[{ label: "Sales" }, { label: "Products" }]} />
        }
        title="Products"
        description="Tenant catalog items and services with default unit pricing."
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
              <span>New product</span>
            </Button>
          ) : undefined
        }
      />

      <FilterToolbar label="Product filters">
        <div className="w-full min-w-[200px] sm:max-w-xs">
          <Label htmlFor="products-search" className="sr-only">
            Search products
          </Label>
          <SearchField
            id="products-search"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setOffset(0);
            }}
            onClear={() => {
              setQ("");
              setOffset(0);
            }}
            placeholder="Search SKU or product name..."
          />
        </div>

        <div className="w-full sm:w-40">
          <Label htmlFor="products-type-filter" className="mb-1 block text-xs text-muted-foreground">
            Type
          </Label>
          <Select
            id="products-type-filter"
            value={productType}
            onChange={(e) => {
              const val = e.target.value;
              setProductType(val === "good" || val === "service" ? val : "");
              setOffset(0);
            }}
          >
            <option value="">All types</option>
            <option value="good">Goods</option>
            <option value="service">Services</option>
          </Select>
        </div>

        <div className="w-full sm:w-40">
          <Label htmlFor="products-status-filter" className="mb-1 block text-xs text-muted-foreground">
            Status
          </Label>
          <Select
            id="products-status-filter"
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

        <div className="w-full sm:w-32">
          <Label htmlFor="products-currency-filter" className="mb-1 block text-xs text-muted-foreground">
            Currency
          </Label>
          <Input
            id="products-currency-filter"
            value={currencyFilter}
            maxLength={3}
            onChange={(e) => {
              setCurrencyFilter(e.target.value.toUpperCase());
              setOffset(0);
            }}
            placeholder="All (USD)"
          />
        </div>
      </FilterToolbar>

      <SalesFeedback
        error={productsQuery.error ?? (deleteError ? new Error(deleteError) : null)}
        onReload={() => void productsQuery.refetch()}
      />
      {deleteError ? (
        <div
          role="alert"
          className="rounded-md border border-danger-border bg-danger-subtle px-3 py-2 text-sm text-danger-subtle-foreground"
        >
          {deleteError}
        </div>
      ) : null}

      {productsQuery.isLoading ? (
        <div className="space-y-3 rounded-lg border border-border bg-card p-4 shadow-card">
          <p className="sr-only">Loading products…</p>
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-8 w-full" />
        </div>
      ) : (
        <DataTable
          ariaLabel="Products"
          columns={columns}
          rows={items}
          rowKey={(row) => row.id}
          emptyState={
            <EmptyState
              icon={<Package className="h-5 w-5" aria-hidden="true" />}
              title="No products match"
              description={
                q || productType || activeFilter || currencyFilter
                  ? "Adjust the search or filters to see catalog items."
                  : "Create your first product or service SKU to use across deals, quotations, and orders."
              }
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
                    <span>New product</span>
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
                itemLabel="products"
                onOffsetChange={setOffset}
              />
            ) : null
          }
        />
      )}

      {modalOpen ? (
        <ProductFormModal
          key={editing?.id ?? "new"}
          open={modalOpen}
          editing={editing}
          onClose={() => {
            setModalOpen(false);
            setEditing(null);
          }}
        />
      ) : null}

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => void confirmDelete()}
        title="Delete product"
        description={
          deleteTarget
            ? `Soft-delete "${deleteTarget.sku} — ${deleteTarget.name}"? Existing quotation and order snapshots preserve historical pricing.`
            : ""
        }
        confirmLabel="Delete product"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </div>
  );
}

export default function ProductsPage() {
  return (
    <SalesRouteGuard permissions={[SALES_PERMS.PRODUCTS_READ]} title="Products">
      <ProductsContent />
    </SalesRouteGuard>
  );
}
