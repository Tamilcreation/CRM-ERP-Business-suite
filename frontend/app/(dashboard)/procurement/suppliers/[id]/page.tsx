"use client";

import { ArrowLeft, ExternalLink, Pencil, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { AP_PERMS } from "@/components/finance/ap-helpers";

import {
  formatWarehouseAddress,
  parseWarehouseAddressInput,
} from "@/components/inventory/inventory-helpers";
import { PageHeader } from "@/components/layout/page-header";
import {
  PROCUREMENT_PERMS,
  ProcurementFeedback,
} from "@/components/procurement/procurement-helpers";
import { ProcurementRouteGuard } from "@/components/procurement/procurement-route-guard";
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
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog } from "@/components/ui/modal";
import { Skeleton } from "@/components/ui/skeleton";
import { useSupplierOutstanding } from "@/hooks/use-ap";
import { useAuth } from "@/hooks/use-auth";
import {
  useDeleteSupplier,
  useSupplierDetail,
  useUpdateSupplier,
} from "@/hooks/use-procurement";
import { parseSalesFormError } from "@/services/sales";
import { toast } from "@/stores/toast-store";
import type { SupplierRead } from "@/types/procurement";

function emptyToNull(value: string): string | null {
  const trimmed = value.trim();
  return trimmed ? trimmed : null;
}

export default function ProcurementSupplierDetailPage() {
  return (
    <ProcurementRouteGuard
      permission={PROCUREMENT_PERMS.SUPPLIERS_READ}
      title="Procurement — Supplier Detail"
    >
      <SupplierDetailContent />
    </ProcurementRouteGuard>
  );
}

function SupplierDetailContent() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const supplierId = typeof params?.id === "string" ? params.id : "";
  const { hasPermission } = useAuth();

  const canManage = hasPermission(PROCUREMENT_PERMS.SUPPLIERS_MANAGE);
  const canReadApBills = hasPermission(AP_PERMS.BILLS_READ);
  const [balanceAsOf, setBalanceAsOf] = useState(() => new Date().toISOString().slice(0, 10));

  const supplierQuery = useSupplierDetail(supplierId, Boolean(supplierId));
  const outstandingQuery = useSupplierOutstanding(
    supplierId,
    balanceAsOf,
    Boolean(supplierId && canReadApBills)
  );
  const updateMutation = useUpdateSupplier(supplierId);
  const deleteMutation = useDeleteSupplier();

  const [isEditing, setIsEditing] = useState(false);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  // Editable form state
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

  const supplier = supplierQuery.data;

  function hydrateForm(sup: SupplierRead) {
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
    setFieldErrors({});
  }

  function startEditing() {
    if (!supplier) return;
    hydrateForm(supplier);
    setActionError(null);
    setIsEditing(true);
  }

  function cancelEditing() {
    if (supplier) {
      hydrateForm(supplier);
    }
    setActionError(null);
    setIsEditing(false);
  }

  async function handleReloadAfterConflict() {
    setActionError(null);
    const refreshed = await supplierQuery.refetch();
    if (refreshed.data) {
      hydrateForm(refreshed.data);
    }
    setIsEditing(false);
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!supplier) return;
    setActionError(null);
    setFieldErrors({});

    const parsedTerms = Number.parseInt(paymentTermsDays, 10);
    if (Number.isNaN(parsedTerms) || parsedTerms < 0 || parsedTerms > 3650) {
      setFieldErrors({ payment_terms_days: "Enter a number between 0 and 3650." });
      return;
    }

    try {
      const updated = await updateMutation.mutateAsync({
        expected_version: supplier.version,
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
        currency: currency.trim().toUpperCase() || supplier.currency,
        tax_id: emptyToNull(taxId),
        tax_registration_type: emptyToNull(taxRegistrationType),
        country_code: countryCode.trim() ? countryCode.trim().toUpperCase() : null,
        state_code: emptyToNull(stateCode),
        notes: emptyToNull(notes),
        is_active: isActive,
      });
      hydrateForm(updated);
      setIsEditing(false);
      toast({ title: `Updated supplier ${updated.code}.`, variant: "success" });
    } catch (err) {
      setActionError(err);
      setFieldErrors(parseSalesFormError(err).fieldErrors);
    }
  }

  async function handleDelete() {
    if (!supplier) return;
    setActionError(null);
    try {
      await deleteMutation.mutateAsync(supplier.id);
      toast({ title: `Deleted supplier ${supplier.code}.`, variant: "success" });
      router.push("/procurement/suppliers");
    } catch (err) {
      setConfirmDeleteOpen(false);
      setActionError(err);
    }
  }

  if (supplierQuery.isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-64" />
        <Skeleton className="h-48 w-full" />
      </div>
    );
  }

  if (supplierQuery.isError || !supplier) {
    return (
      <ErrorState
        title="Supplier not found"
        message={
          supplierQuery.error instanceof Error
            ? supplierQuery.error.message
            : "This supplier could not be loaded."
        }
        onRetry={() => void supplierQuery.refetch()}
      />
    );
  }

  return (
    <div className="min-w-0 space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Overview", href: "/dashboard" },
              { label: "Suppliers", href: "/procurement/suppliers" },
              { label: supplier.code },
            ]}
          />
        }
        title={`${supplier.code} — ${supplier.name}`}
        description={`Default currency ${supplier.currency} · ${
          supplier.payment_terms_label || `Net ${supplier.payment_terms_days}`
        } · v${supplier.version}`}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" variant="outline" asChild>
              <Link href="/procurement/suppliers">
                <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                <span>Back to suppliers</span>
              </Link>
            </Button>
            {canManage && !isEditing ? (
              <Button type="button" variant="outline" onClick={startEditing}>
                <Pencil className="h-4 w-4" aria-hidden="true" />
                <span>Edit supplier</span>
              </Button>
            ) : null}
            {canManage ? (
              <Button
                type="button"
                variant="danger"
                onClick={() => setConfirmDeleteOpen(true)}
              >
                <Trash2 className="h-4 w-4" aria-hidden="true" />
                <span>Delete</span>
              </Button>
            ) : null}
          </div>
        }
      />

      <ProcurementFeedback
        error={actionError}
        onReload={() => void handleReloadAfterConflict()}
      />

      {isEditing ? (
        <Card>
          <CardHeader>
            <CardTitle>Edit Supplier</CardTitle>
            <CardDescription>
              Updates send expected_version={supplier.version} to guard against concurrent edits.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={(event) => void handleSave(event)} className="space-y-4">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                <div className="space-y-1.5">
                  <Label htmlFor="detail-code">Code *</Label>
                  <Input
                    id="detail-code"
                    value={code}
                    onChange={(e) => setCode(e.target.value.toUpperCase())}
                    maxLength={32}
                    required
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="detail-name">Name *</Label>
                  <Input
                    id="detail-name"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    maxLength={160}
                    required
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="detail-legal">Legal Name</Label>
                  <Input
                    id="detail-legal"
                    value={legalName}
                    onChange={(e) => setLegalName(e.target.value)}
                    maxLength={200}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="detail-currency">Currency *</Label>
                  <Input
                    id="detail-currency"
                    value={currency}
                    onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                    maxLength={3}
                    required
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="detail-terms-days">Payment Terms (days)</Label>
                  <Input
                    id="detail-terms-days"
                    type="number"
                    min={0}
                    max={3650}
                    value={paymentTermsDays}
                    onChange={(e) => setPaymentTermsDays(e.target.value)}
                    aria-invalid={Boolean(fieldErrors.payment_terms_days)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="detail-terms-label">Terms Label</Label>
                  <Input
                    id="detail-terms-label"
                    value={paymentTermsLabel}
                    onChange={(e) => setPaymentTermsLabel(e.target.value)}
                    maxLength={64}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="detail-email">Email</Label>
                  <Input
                    id="detail-email"
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    maxLength={255}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="detail-phone">Phone</Label>
                  <Input
                    id="detail-phone"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    maxLength={40}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="detail-website">Website</Label>
                  <Input
                    id="detail-website"
                    value={website}
                    onChange={(e) => setWebsite(e.target.value)}
                    maxLength={255}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="detail-contact-name">Primary Contact</Label>
                  <Input
                    id="detail-contact-name"
                    value={contactName}
                    onChange={(e) => setContactName(e.target.value)}
                    maxLength={120}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="detail-contact-email">Contact Email</Label>
                  <Input
                    id="detail-contact-email"
                    type="email"
                    value={contactEmail}
                    onChange={(e) => setContactEmail(e.target.value)}
                    maxLength={255}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="detail-contact-phone">Contact Phone</Label>
                  <Input
                    id="detail-contact-phone"
                    value={contactPhone}
                    onChange={(e) => setContactPhone(e.target.value)}
                    maxLength={40}
                  />
                </div>
                <div className="space-y-1.5 sm:col-span-2 lg:col-span-3">
                  <Label htmlFor="detail-address">Address</Label>
                  <Input
                    id="detail-address"
                    value={address}
                    onChange={(e) => setAddress(e.target.value)}
                    maxLength={255}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="detail-tax-id">Tax ID</Label>
                  <Input
                    id="detail-tax-id"
                    value={taxId}
                    onChange={(e) => setTaxId(e.target.value)}
                    maxLength={64}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="detail-tax-type">Tax Registration Type</Label>
                  <Input
                    id="detail-tax-type"
                    value={taxRegistrationType}
                    onChange={(e) => setTaxRegistrationType(e.target.value)}
                    maxLength={32}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="detail-country">Country Code</Label>
                  <Input
                    id="detail-country"
                    value={countryCode}
                    onChange={(e) => setCountryCode(e.target.value.toUpperCase())}
                    maxLength={2}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="detail-state">State / Region Code</Label>
                  <Input
                    id="detail-state"
                    value={stateCode}
                    onChange={(e) => setStateCode(e.target.value)}
                    maxLength={16}
                  />
                </div>
                <div className="space-y-1.5 sm:col-span-2">
                  <Label htmlFor="detail-notes">Notes</Label>
                  <Input
                    id="detail-notes"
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
              <div className="flex flex-wrap justify-end gap-2">
                <Button type="button" variant="outline" onClick={cancelEditing}>
                  Cancel edit
                </Button>
                <Button type="submit" disabled={updateMutation.isPending}>
                  Save changes
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <div className="flex items-center justify-between gap-2">
                <CardTitle>Commercial Profile</CardTitle>
                <Badge variant={supplier.is_active ? "success" : "secondary"}>
                  {supplier.is_active ? "Active" : "Inactive"}
                </Badge>
              </div>
            </CardHeader>
            <CardContent className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-2">
              <div>
                <p className="text-xs text-muted-foreground">Legal Name</p>
                <p className="font-medium text-foreground">{supplier.legal_name ?? "—"}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Currency & Terms</p>
                <p className="font-medium text-foreground">
                  {supplier.currency} · {supplier.payment_terms_label || `Net ${supplier.payment_terms_days}`}
                </p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Company Email</p>
                <p className="text-foreground">{supplier.email ?? "—"}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Company Phone</p>
                <p className="text-foreground">{supplier.phone ?? "—"}</p>
              </div>
              <div className="sm:col-span-2">
                <p className="text-xs text-muted-foreground">Address</p>
                <p className="text-foreground">
                  {formatWarehouseAddress(supplier.address) || "—"}
                </p>
              </div>
              {supplier.notes ? (
                <div className="sm:col-span-2">
                  <p className="text-xs text-muted-foreground">Notes</p>
                  <p className="text-foreground">{supplier.notes}</p>
                </div>
              ) : null}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Primary Contact & Tax Metadata</CardTitle>
            </CardHeader>
            <CardContent className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-2">
              <div>
                <p className="text-xs text-muted-foreground">Contact Name</p>
                <p className="font-medium text-foreground">{supplier.contact_name ?? "—"}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Contact Email</p>
                <p className="text-foreground">{supplier.contact_email ?? "—"}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Contact Phone</p>
                <p className="text-foreground">{supplier.contact_phone ?? "—"}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Website</p>
                <p className="text-foreground">{supplier.website ?? "—"}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Tax ID</p>
                <p className="text-foreground">{supplier.tax_id ?? "—"}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Tax Registration Type</p>
                <p className="text-foreground">{supplier.tax_registration_type ?? "—"}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Country / State</p>
                <p className="text-foreground">
                  {[supplier.country_code, supplier.state_code].filter(Boolean).join(" · ") || "—"}
                </p>
              </div>
            </CardContent>
          </Card>
        </div>
      )}

      {canReadApBills ? (
        <Card>
          <CardHeader className="flex flex-wrap items-end justify-between gap-3">
            <div className="space-y-1">
              <CardTitle>AP Outstanding Balance</CardTitle>
              <CardDescription>
                Posted bills + AP credit notes − AP debit notes − paid. Supplier payments and
                allocations are deferred to Phase 3D-3; unpaid balances have not been settled.
              </CardDescription>
            </div>
            <div className="flex flex-wrap items-end gap-2">
              <div className="space-y-1">
                <Label htmlFor="supplier-balance-as-of">As-of Date</Label>
                <Input
                  id="supplier-balance-as-of"
                  type="date"
                  value={balanceAsOf}
                  onChange={(e) => setBalanceAsOf(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <Button variant="outline" asChild className="min-h-[44px] sm:min-h-0">
                <Link href={`/finance/bills?supplier_id=${supplier.id}`}>
                  <span>View Supplier Bills</span>
                  <ExternalLink className="ml-1.5 h-3.5 w-3.5" aria-hidden="true" />
                </Link>
              </Button>
            </div>
          </CardHeader>
          <CardContent>
            {outstandingQuery.isLoading ? (
              <Skeleton className="h-20 w-full" />
            ) : outstandingQuery.isError || !outstandingQuery.data ? (
              <p className="text-xs text-danger">
                Supplier outstanding balance is unavailable. Incomplete values are never shown as
                zero.
              </p>
            ) : (
              <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-5">
                <div className="rounded-lg border border-border bg-surface-subtle p-3">
                  <p className="text-muted-foreground">Posted Bills (+)</p>
                  <p className="mt-1 font-mono text-sm font-medium tabular-nums">
                    {outstandingQuery.data.currency} {outstandingQuery.data.posted_bills_total}
                  </p>
                </div>
                <div className="rounded-lg border border-border bg-surface-subtle p-3">
                  <p className="text-muted-foreground">Credit Notes (+)</p>
                  <p className="mt-1 font-mono text-sm font-medium tabular-nums">
                    {outstandingQuery.data.currency}{" "}
                    {outstandingQuery.data.posted_credit_notes_total}
                  </p>
                </div>
                <div className="rounded-lg border border-border bg-surface-subtle p-3">
                  <p className="text-muted-foreground">Debit Notes (−)</p>
                  <p className="mt-1 font-mono text-sm font-medium tabular-nums">
                    {outstandingQuery.data.currency}{" "}
                    {outstandingQuery.data.posted_debit_notes_total}
                  </p>
                </div>
                <div className="rounded-lg border border-border bg-surface-subtle p-3">
                  <p className="text-muted-foreground">Amount Paid (3D-3)</p>
                  <p className="mt-1 font-mono text-sm font-medium tabular-nums">
                    {outstandingQuery.data.currency} {outstandingQuery.data.amount_paid}
                  </p>
                </div>
                <div className="rounded-lg border border-primary/30 bg-primary/5 p-3">
                  <p className="text-muted-foreground">Outstanding Payable</p>
                  <p className="mt-1 font-mono text-sm font-semibold tabular-nums text-foreground">
                    {outstandingQuery.data.currency} {outstandingQuery.data.outstanding_balance}
                  </p>
                </div>
              </div>
            )}
          </CardContent>
        </Card>
      ) : null}

      <ConfirmDialog
        open={confirmDeleteOpen}
        onClose={() => setConfirmDeleteOpen(false)}
        onConfirm={() => void handleDelete()}
        title="Delete supplier"
        description={`Delete supplier ${supplier.code} (${supplier.name})? Open procurement documents block deletion.`}
        confirmLabel="Delete supplier"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </div>
  );
}
