"use client";

import { Download, Pencil, Plus, Trash2, Truck } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import {
  formatWarehouseAddress,
  parseWarehouseAddressInput,
} from "@/components/inventory/inventory-helpers";
import { downloadCsvFile } from "@/components/inventory/inventory-helpers";
import { PageHeader } from "@/components/layout/page-header";
import {
  PROCUREMENT_PERMS,
  ProcurementFeedback,
} from "@/components/procurement/procurement-helpers";
import { ProcurementRouteGuard } from "@/components/procurement/procurement-route-guard";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Pagination } from "@/components/ui/pagination";
import { SearchField } from "@/components/ui/search-field";
import { Select } from "@/components/ui/select";
import { useAuth } from "@/hooks/use-auth";
import {
  useCreateSupplier,
  useDeleteSupplier,
  useSuppliers,
  useUpdateSupplier,
} from "@/hooks/use-procurement";
import { exportSuppliersCsv } from "@/services/procurement";
import { parseSalesFormError } from "@/services/sales";
import { toast } from "@/stores/toast-store";
import type { SupplierRead } from "@/types/procurement";

const PAGE_LIMIT = 20;

export default function ProcurementSuppliersPage() {
  return (
    <ProcurementRouteGuard
      permission={PROCUREMENT_PERMS.SUPPLIERS_READ}
      title="Procurement — Suppliers"
    >
      <SuppliersContent />
    </ProcurementRouteGuard>
  );
}

function emptyToNull(value: string): string | null {
  const trimmed = value.trim();
  return trimmed ? trimmed : null;
}

function SuppliersContent() {
  const { hasPermission } = useAuth();
  const canManage = hasPermission(PROCUREMENT_PERMS.SUPPLIERS_MANAGE);
  const canExport = hasPermission(PROCUREMENT_PERMS.SUPPLIERS_EXPORT);

  const [search, setSearch] = useState("");
  const [activeFilter, setActiveFilter] = useState<"all" | "active" | "inactive">("all");
  const [currencyFilter, setCurrencyFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [pageError, setPageError] = useState<unknown>(null);
  const [isExporting, setIsExporting] = useState(false);

  // Modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<SupplierRead | null>(null);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [legalName, setLegalName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [website, setWebsite] = useState("");
  const [contactName, setContactName] = useState("");
  const [contactEmail, setContactEmail] = useState("");
  const [contactPhone, setContactPhone] = useState("");
  const [address, setAddress] = useState("");
  const [paymentTermsDays, setPaymentTermsDays] = useState("30");
  const [paymentTermsLabel, setPaymentTermsLabel] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [taxId, setTaxId] = useState("");
  const [taxRegistrationType, setTaxRegistrationType] = useState("");
  const [countryCode, setCountryCode] = useState("");
  const [stateCode, setStateCode] = useState("");
  const [notes, setNotes] = useState("");
  const [isActive, setIsActive] = useState(true);
  const [modalError, setModalError] = useState<unknown>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const createKey = useIdempotencyIntent();

  const [deleting, setDeleting] = useState<SupplierRead | null>(null);

  const listParams = {
    q: search.trim() || undefined,
    is_active: activeFilter === "all" ? undefined : activeFilter === "active",
    currency: currencyFilter.trim() ? currencyFilter.trim().toUpperCase() : undefined,
    limit: PAGE_LIMIT,
    offset,
  };

  const suppliersQuery = useSuppliers(listParams);
  const createMutation = useCreateSupplier();
  const updateMutation = useUpdateSupplier(editing?.id ?? "");
  const deleteMutation = useDeleteSupplier();

  const items = suppliersQuery.data?.items ?? [];
  const total = suppliersQuery.data?.meta.total ?? 0;

  function resetForm() {
    setCode("");
    setName("");
    setLegalName("");
    setEmail("");
    setPhone("");
    setWebsite("");
    setContactName("");
    setContactEmail("");
    setContactPhone("");
    setAddress("");
    setPaymentTermsDays("30");
    setPaymentTermsLabel("");
    setCurrency("USD");
    setTaxId("");
    setTaxRegistrationType("");
    setCountryCode("");
    setStateCode("");
    setNotes("");
    setIsActive(true);
    setModalError(null);
    setFieldErrors({});
  }

  function closeModal() {
    setModalOpen(false);
    setEditing(null);
    resetForm();
  }

  function openCreate() {
    setEditing(null);
    resetForm();
    createKey.resetKey();
    setModalOpen(true);
  }

  function applySupplierToForm(sup: SupplierRead) {
    setEditing(sup);
    setCode(sup.code);
    setName(sup.name);
    setLegalName(sup.legal_name ?? "");
    setEmail(sup.email ?? "");
    setPhone(sup.phone ?? "");
    setWebsite(sup.website ?? "");
    setContactName(sup.contact_name ?? "");
    setContactEmail(sup.contact_email ?? "");
    setContactPhone(sup.contact_phone ?? "");
    setAddress(formatWarehouseAddress(sup.address));
    setPaymentTermsDays(String(sup.payment_terms_days));
    setPaymentTermsLabel(sup.payment_terms_label ?? "");
    setCurrency(sup.currency);
    setTaxId(sup.tax_id ?? "");
    setTaxRegistrationType(sup.tax_registration_type ?? "");
    setCountryCode(sup.country_code ?? "");
    setStateCode(sup.state_code ?? "");
    setNotes(sup.notes ?? "");
    setIsActive(sup.is_active);
    setModalError(null);
    setFieldErrors({});
  }

  function openEdit(sup: SupplierRead) {
    applySupplierToForm(sup);
    setModalOpen(true);
  }

  async function handleReloadAfterConflict() {
    setPageError(null);
    setModalError(null);
    const result = await suppliersQuery.refetch();
    if (editing && result.data) {
      const latest = result.data.items.find((item) => item.id === editing.id);
      if (latest) {
        applySupplierToForm(latest);
      } else {
        closeModal();
      }
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setModalError(null);
    setFieldErrors({});

    const parsedTerms = Number.parseInt(paymentTermsDays, 10);
    if (Number.isNaN(parsedTerms) || parsedTerms < 0 || parsedTerms > 3650) {
      setFieldErrors({ payment_terms_days: "Enter a number between 0 and 3650." });
      return;
    }

    const baseFields = {
      code: code.trim().toUpperCase(),
      name: name.trim(),
      legal_name: emptyToNull(legalName),
      email: emptyToNull(email),
      phone: emptyToNull(phone),
      website: emptyToNull(website),
      contact_name: emptyToNull(contactName),
      contact_email: emptyToNull(contactEmail),
      contact_phone: emptyToNull(contactPhone),
      address: parseWarehouseAddressInput(address),
      payment_terms_days: parsedTerms,
      payment_terms_label: emptyToNull(paymentTermsLabel),
      currency: currency.trim().toUpperCase() || undefined,
      tax_id: emptyToNull(taxId),
      tax_registration_type: emptyToNull(taxRegistrationType),
      country_code: countryCode.trim() ? countryCode.trim().toUpperCase() : null,
      state_code: emptyToNull(stateCode),
      notes: emptyToNull(notes),
      is_active: isActive,
    };

    try {
      if (editing) {
        const updated = await updateMutation.mutateAsync({
          expected_version: editing.version,
          ...baseFields,
        });
        toast({ title: `Updated supplier ${updated.code}.`, variant: "success" });
        closeModal();
      } else {
        const created = await createKey.runOnce((key) =>
          createMutation.mutateAsync({
            payload: baseFields,
            idempotencyKey: key,
          })
        );
        if (!created) return;
        toast({ title: `Created supplier ${created.code}.`, variant: "success" });
        closeModal();
      }
    } catch (err) {
      setModalError(err);
      setFieldErrors(parseSalesFormError(err).fieldErrors);
    }
  }

  async function handleDelete() {
    if (!deleting) return;
    setPageError(null);
    try {
      await deleteMutation.mutateAsync(deleting.id);
      toast({ title: `Deleted supplier ${deleting.code}.`, variant: "success" });
      setDeleting(null);
    } catch (err) {
      setDeleting(null);
      setPageError(err);
    }
  }

  async function handleExportCsv() {
    setIsExporting(true);
    setPageError(null);
    try {
      const csv = await exportSuppliersCsv({
        q: search.trim() || undefined,
        is_active: activeFilter === "all" ? undefined : activeFilter === "active",
        currency: currencyFilter.trim() ? currencyFilter.trim().toUpperCase() : undefined,
      });
      downloadCsvFile(csv, "suppliers.csv");
      toast({ title: "Exported suppliers CSV.", variant: "success" });
    } catch (err) {
      setPageError(err);
    } finally {
      setIsExporting(false);
    }
  }

  const columns: DataTableColumn<SupplierRead>[] = [
    {
      key: "code",
      header: "Code",
      cell: (row) => (
        <Link
          href={`/procurement/suppliers/${row.id}`}
          className="font-mono text-xs font-medium text-primary hover:underline"
        >
          {row.code}
        </Link>
      ),
    },
    {
      key: "name",
      header: "Supplier Name",
      cell: (row) => (
        <div className="min-w-0">
          <Link
            href={`/procurement/suppliers/${row.id}`}
            className="font-medium text-foreground hover:underline"
          >
            {row.name}
          </Link>
          {row.legal_name ? (
            <p className="truncate text-xs text-muted-foreground">{row.legal_name}</p>
          ) : null}
        </div>
      ),
    },
    {
      key: "contact",
      header: "Contact",
      cell: (row) => (
        <div className="text-xs text-muted-foreground">
          <p className="text-foreground">{row.contact_name ?? "—"}</p>
          <p>{row.contact_email ?? row.email ?? "—"}</p>
        </div>
      ),
    },
    {
      key: "terms",
      header: "Terms",
      cell: (row) => (
        <span className="text-xs text-muted-foreground">
          {row.payment_terms_label || `Net ${row.payment_terms_days}`} · {row.currency}
        </span>
      ),
    },
    {
      key: "status",
      header: "Status",
      cell: (row) => (
        <Badge variant={row.is_active ? "success" : "secondary"}>
          {row.is_active ? "Active" : "Inactive"}
        </Badge>
      ),
    },
  ];

  if (canManage) {
    columns.push({
      key: "actions",
      header: "Actions",
      align: "right",
      cell: (row) => (
        <div className="inline-flex flex-wrap items-center justify-end gap-1.5">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => openEdit(row)}
          >
            <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Edit</span>
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => setDeleting(row)}
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Delete</span>
          </Button>
        </div>
      ),
    });
  }

  return (
    <div className="min-w-0 space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Overview", href: "/dashboard" },
              { label: "Suppliers" },
            ]}
          />
        }
        title="Suppliers"
        description="Manage vendor records, payment terms, default currency, and contact details."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {canExport ? (
              <Button
                type="button"
                variant="outline"
                onClick={() => void handleExportCsv()}
                disabled={isExporting}
              >
                <Download className="h-4 w-4" aria-hidden="true" />
                <span>{isExporting ? "Exporting..." : "Export CSV"}</span>
              </Button>
            ) : null}
            {canManage ? (
              <Button type="button" onClick={openCreate}>
                <Plus className="h-4 w-4" aria-hidden="true" />
                <span>New Supplier</span>
              </Button>
            ) : null}
          </div>
        }
      />

      <ProcurementFeedback
        error={pageError}
        onReload={() => void handleReloadAfterConflict()}
      />

      <FilterToolbar label="Supplier filters">
        <div className="min-w-0 flex-1 basis-56">
          <Label htmlFor="supplier-search" className="sr-only">
            Search suppliers
          </Label>
          <SearchField
            id="supplier-search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setOffset(0);
            }}
            onClear={() => {
              setSearch("");
              setOffset(0);
            }}
            placeholder="Search supplier code or name..."
          />
        </div>
        <div className="w-full sm:w-44">
          <Label htmlFor="supplier-status-filter" className="sr-only">
            Status
          </Label>
          <Select
            id="supplier-status-filter"
            aria-label="Filter supplier status"
            value={activeFilter}
            onChange={(e) => {
              setActiveFilter(e.target.value as "all" | "active" | "inactive");
              setOffset(0);
            }}
          >
            <option value="all">All statuses</option>
            <option value="active">Active only</option>
            <option value="inactive">Inactive only</option>
          </Select>
        </div>
        <div className="w-full sm:w-36">
          <Label htmlFor="supplier-currency-filter" className="sr-only">
            Currency
          </Label>
          <Input
            id="supplier-currency-filter"
            aria-label="Filter currency"
            placeholder="Currency (USD)"
            value={currencyFilter}
            maxLength={3}
            onChange={(e) => {
              setCurrencyFilter(e.target.value.toUpperCase());
              setOffset(0);
            }}
          />
        </div>
      </FilterToolbar>

      {suppliersQuery.isError ? (
        <ErrorState
          title="Unable to load suppliers"
          message={
            suppliersQuery.error instanceof Error
              ? suppliersQuery.error.message
              : "Failed to fetch suppliers."
          }
          onRetry={() => void suppliersQuery.refetch()}
        />
      ) : (
        <DataTable
          ariaLabel="Suppliers"
          columns={columns}
          rows={items}
          rowKey={(row) => row.id}
          loading={suppliersQuery.isLoading}
          minWidthClassName="min-w-[680px]"
          emptyState={
            <EmptyState
              icon={<Truck className="h-5 w-5" />}
              title="No suppliers yet"
              description={
                canManage
                  ? "Add your first supplier to create purchase requisitions and purchase orders."
                  : "No suppliers match your current filters."
              }
              action={
                canManage ? (
                  <Button type="button" onClick={openCreate}>
                    <Plus className="h-4 w-4" aria-hidden="true" />
                    <span>New Supplier</span>
                  </Button>
                ) : undefined
              }
            />
          }
          footer={
            total > 0 ? (
              <Pagination
                limit={PAGE_LIMIT}
                offset={offset}
                total={total}
                visibleCount={items.length}
                itemLabel="suppliers"
                onOffsetChange={setOffset}
              />
            ) : undefined
          }
        />
      )}

      <Modal
        open={modalOpen}
        onClose={closeModal}
        title={editing ? `Edit Supplier ${editing.code}` : "New Supplier"}
        description={
          editing
            ? "Update supplier master record using optimistic version locking."
            : "Register a tenant supplier for procurement documents."
        }
        className="max-w-2xl"
      >
        <form onSubmit={(event) => void handleSubmit(event)} className="space-y-4">
          <ProcurementFeedback
            error={modalError}
            onReload={() => void handleReloadAfterConflict()}
          />

          <div className="max-h-[65vh] space-y-4 overflow-y-auto pr-1">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="sup-code">Code *</Label>
                <Input
                  id="sup-code"
                  value={code}
                  onChange={(e) => setCode(e.target.value.toUpperCase())}
                  maxLength={32}
                  required
                  placeholder="SUP-001"
                  aria-invalid={Boolean(fieldErrors.code)}
                />
                {fieldErrors.code ? (
                  <p className="text-xs text-destructive">{fieldErrors.code}</p>
                ) : null}
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="sup-name">Supplier Name *</Label>
                <Input
                  id="sup-name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  maxLength={160}
                  required
                  placeholder="Acme Components Ltd"
                  aria-invalid={Boolean(fieldErrors.name)}
                />
                {fieldErrors.name ? (
                  <p className="text-xs text-destructive">{fieldErrors.name}</p>
                ) : null}
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="sup-legal">Legal Name</Label>
                <Input
                  id="sup-legal"
                  value={legalName}
                  onChange={(e) => setLegalName(e.target.value)}
                  maxLength={200}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="sup-currency">Default Currency *</Label>
                <Input
                  id="sup-currency"
                  value={currency}
                  onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                  maxLength={3}
                  required
                  placeholder="USD"
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="sup-terms-days">Payment Terms (days)</Label>
                <Input
                  id="sup-terms-days"
                  type="number"
                  min={0}
                  max={3650}
                  value={paymentTermsDays}
                  onChange={(e) => setPaymentTermsDays(e.target.value)}
                  aria-invalid={Boolean(fieldErrors.payment_terms_days)}
                />
                {fieldErrors.payment_terms_days ? (
                  <p className="text-xs text-destructive">{fieldErrors.payment_terms_days}</p>
                ) : null}
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="sup-terms-label">Terms Label</Label>
                <Input
                  id="sup-terms-label"
                  value={paymentTermsLabel}
                  onChange={(e) => setPaymentTermsLabel(e.target.value)}
                  maxLength={64}
                  placeholder="Net 30"
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="sup-email">Company Email</Label>
                <Input
                  id="sup-email"
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  maxLength={255}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="sup-phone">Company Phone</Label>
                <Input
                  id="sup-phone"
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  maxLength={40}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="sup-contact-name">Primary Contact</Label>
                <Input
                  id="sup-contact-name"
                  value={contactName}
                  onChange={(e) => setContactName(e.target.value)}
                  maxLength={120}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="sup-contact-email">Contact Email</Label>
                <Input
                  id="sup-contact-email"
                  type="email"
                  value={contactEmail}
                  onChange={(e) => setContactEmail(e.target.value)}
                  maxLength={255}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="sup-contact-phone">Contact Phone</Label>
                <Input
                  id="sup-contact-phone"
                  value={contactPhone}
                  onChange={(e) => setContactPhone(e.target.value)}
                  maxLength={40}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="sup-website">Website</Label>
                <Input
                  id="sup-website"
                  value={website}
                  onChange={(e) => setWebsite(e.target.value)}
                  maxLength={255}
                  placeholder="https://vendor.example.com"
                />
              </div>

              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="sup-address">Address</Label>
                <Input
                  id="sup-address"
                  value={address}
                  onChange={(e) => setAddress(e.target.value)}
                  maxLength={255}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="sup-tax-id">Tax ID (optional)</Label>
                <Input
                  id="sup-tax-id"
                  value={taxId}
                  onChange={(e) => setTaxId(e.target.value)}
                  maxLength={64}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="sup-tax-type">Tax Registration Type</Label>
                <Input
                  id="sup-tax-type"
                  value={taxRegistrationType}
                  onChange={(e) => setTaxRegistrationType(e.target.value)}
                  maxLength={32}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="sup-country">Country Code</Label>
                <Input
                  id="sup-country"
                  value={countryCode}
                  onChange={(e) => setCountryCode(e.target.value.toUpperCase())}
                  maxLength={2}
                  placeholder="US"
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="sup-state">State / Region Code</Label>
                <Input
                  id="sup-state"
                  value={stateCode}
                  onChange={(e) => setStateCode(e.target.value)}
                  maxLength={16}
                />
              </div>

              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="sup-notes">Notes</Label>
                <Input
                  id="sup-notes"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  maxLength={2000}
                />
              </div>

              <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 text-sm text-foreground sm:min-h-0">
                <input
                  type="checkbox"
                  checked={isActive}
                  onChange={(e) => setIsActive(e.target.checked)}
                  className="h-4 w-4 accent-primary"
                />
                <span>Active supplier</span>
              </label>
            </div>
          </div>

          <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-4">
            <Button type="button" variant="outline" onClick={closeModal}>
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={createMutation.isPending || updateMutation.isPending}
            >
              {editing ? "Save changes" : "Create supplier"}
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(deleting)}
        onClose={() => setDeleting(null)}
        onConfirm={() => void handleDelete()}
        title="Delete supplier"
        description={
          deleting
            ? `Delete supplier ${deleting.code} (${deleting.name})? Suppliers referenced by open requisitions, purchase orders, or draft receipts cannot be deleted.`
            : ""
        }
        confirmLabel="Delete supplier"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </div>
  );
}
