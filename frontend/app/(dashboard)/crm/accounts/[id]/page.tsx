"use client";

import { Pencil, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { RecordTimelinePanel } from "@/components/crm/record-timeline-panel";
import { useEffect, useState, type FormEvent } from "react";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { CrmStatusBadge, CrmTagChip } from "@/components/crm/status-badge";
import {
  checkGstinHint,
  INDIAN_GST_STATES,
  TAX_REGISTRATION_OPTIONS,
} from "@/components/finance/ar-helpers";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import {
  useAccount,
  useContacts,
  useDeleteAccount,
  useDetachTag,
  useEntityTags,
  useUpdateAccount,
} from "@/hooks/use-crm";
import { parseCrmApiError } from "@/services/crm";
import { toast } from "@/stores/toast-store";
import type { AccountStatus } from "@/types/crm";

export default function CrmAccountDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const accountId = typeof params?.id === "string" ? params.id : "";

  const { hasPermission } = useAuth();
  const canRead = hasPermission("crm:accounts:read");
  const canUpdate = hasPermission("crm:accounts:update");
  const canDelete = hasPermission("crm:accounts:delete");
  const canReadContacts = hasPermission("crm:contacts:read");
  const canReadTags =
    canRead || hasPermission("crm:leads:read") || hasPermission("crm:tags:manage");

  const accountQuery = useAccount(accountId, Boolean(accountId && canRead));
  const contactsQuery = useContacts(
    { account_id: accountId, limit: 50, offset: 0 },
    Boolean(accountId && canRead && canReadContacts)
  );
  const tagsQuery = useEntityTags("account", accountId, Boolean(accountId && canRead && canReadTags));

  const updateMutation = useUpdateAccount(accountId);
  const deleteMutation = useDeleteAccount();
  const detachTagMutation = useDetachTag();

  const [editing, setEditing] = useState(false);
  const [name, setName] = useState("");
  const [industry, setIndustry] = useState("");
  const [website, setWebsite] = useState("");
  const [phone, setPhone] = useState("");
  const [annualRevenue, setAnnualRevenue] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [status, setStatus] = useState<AccountStatus>("active");
  const [taxRegType, setTaxRegType] = useState("");
  const [taxId, setTaxId] = useState("");
  const [countryCode, setCountryCode] = useState("");
  const [stateCode, setStateCode] = useState("");
  const gstinHint =
    taxRegType === "registered" ? checkGstinHint(taxId, stateCode || null) : null;

  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    const acc = accountQuery.data;
    if (!acc) return;
    setName(acc.name);
    setIndustry(acc.industry ?? "");
    setWebsite(acc.website ?? "");
    setPhone(acc.phone ?? "");
    setAnnualRevenue(acc.annual_revenue ?? "");
    setCurrency(acc.currency);
    setStatus((acc.status as AccountStatus) || "active");
    setTaxRegType(acc.tax_registration_type ?? "");
    setTaxId(acc.tax_id ?? "");
    setCountryCode(acc.country_code ?? "");
    setStateCode(acc.state_code ?? "");
  }, [accountQuery.data]);

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setActionError(null);
    setStatusMessage(null);
    setFieldErrors({});
    try {
      await updateMutation.mutateAsync({
        name: name.trim(),
        industry: industry.trim() || null,
        website: website.trim() || null,
        phone: phone.trim() || null,
        annual_revenue: annualRevenue.trim() || null,
        currency: currency.trim().toUpperCase(),
        status,
        tax_registration_type: (taxRegType || null) as
          | "registered"
          | "unregistered"
          | "composition"
          | "sez"
          | "overseas"
          | null,
        tax_id: taxId.trim() ? taxId.trim().toUpperCase() : null,
        country_code: countryCode.trim() ? countryCode.trim().toUpperCase() : null,
        state_code: stateCode.trim() || null,
      });
      setEditing(false);
      setStatusMessage("Company updated.");
      toast({ title: "Company updated.", variant: "success" });
    } catch (error) {
      const parsed = parseCrmApiError(error, "Unable to update company.");
      setActionError(parsed.summary);
      setFieldErrors(parsed.fieldErrors);
    }
  }

  async function handleDelete() {
    if (!accountId) return;
    setActionError(null);
    setStatusMessage(null);
    try {
      await deleteMutation.mutateAsync(accountId);
      setConfirmDeleteOpen(false);
      toast({ title: "Company deleted.", variant: "success" });
      router.push("/crm/accounts");
    } catch (error) {
      setConfirmDeleteOpen(false);
      setActionError(parseCrmApiError(error, "Unable to delete company.").summary);
    }
  }

  async function handleDetachTag(tagId: string) {
    if (!accountId) return;
    setActionError(null);
    setStatusMessage(null);
    try {
      await detachTagMutation.mutateAsync({
        entity_type: "account",
        entity_id: accountId,
        tag_id: tagId,
      });
      setStatusMessage("Tag removed from company.");
      toast({ title: "Tag removed from company.", variant: "success" });
    } catch (error) {
      setActionError(parseCrmApiError(error, "Unable to remove tag.").summary);
    }
  }

  const account = accountQuery.data;

  return (
    <CrmRouteGuard permission="crm:accounts:read" title="Company Details">
      <div className="space-y-6">
        <PageHeader
          breadcrumbs={
            <Breadcrumbs
              items={[
                { label: "CRM", href: "/crm/deals" },
                { label: "Companies", href: "/crm/accounts" },
                { label: "Details" },
              ]}
            />
          }
          title={account ? account.name : "Company Details"}
          description="Account profile, active contacts, and soft-delete dependency checks."
          actions={
            <>
              <Button asChild variant="outline" size="sm">
                <Link href="/crm/accounts">Back to Companies</Link>
              </Button>
              {account && canUpdate ? (
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  onClick={() => setEditing((prev) => !prev)}
                >
                  <Pencil className="h-4 w-4" aria-hidden="true" />
                  <span>{editing ? "Cancel Edit" : "Edit Company"}</span>
                </Button>
              ) : null}
              {account && canDelete ? (
                <Button
                  type="button"
                  variant="danger"
                  size="sm"
                  disabled={deleteMutation.isPending}
                  onClick={() => setConfirmDeleteOpen(true)}
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                  <span>Delete Company</span>
                </Button>
              ) : null}
            </>
          }
        />

        {statusMessage ? (
          <p className="sr-only" role="status" aria-live="polite">
            {statusMessage}
          </p>
        ) : null}

        {actionError ? <ErrorState title="" message={actionError} /> : null}

        {accountQuery.isLoading ? (
          <div className="grid gap-6 lg:grid-cols-2" aria-busy="true" aria-label="Loading company details">
            <p className="sr-only">Loading company details...</p>
            <Card>
              <CardHeader>
                <Skeleton className="h-5 w-36" />
              </CardHeader>
              <CardContent className="space-y-3">
                <Skeleton className="h-12 w-full" />
                <Skeleton className="h-12 w-full" />
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <Skeleton className="h-5 w-36" />
              </CardHeader>
              <CardContent className="space-y-3">
                <Skeleton className="h-12 w-full" />
              </CardContent>
            </Card>
          </div>
        ) : accountQuery.isError || !account ? (
          <ErrorState
            title=""
            message={parseCrmApiError(accountQuery.error, "Company not found.").summary}
            onRetry={() => void accountQuery.refetch()}
            retryLabel="Retry"
          />
        ) : editing ? (
          <Card>
            <form onSubmit={handleSave} noValidate>
              <CardHeader>
                <CardTitle>Edit Company</CardTitle>
                <CardDescription>Update company profile, status, and billing currency.</CardDescription>
              </CardHeader>
              <CardContent className="grid gap-4 md:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor="editAccName">Company Name *</Label>
                  <Input
                    id="editAccName"
                    value={name}
                    aria-invalid={Boolean(fieldErrors.name)}
                    onChange={(e) => setName(e.target.value)}
                    required
                  />
                  {fieldErrors.name ? (
                    <p className="text-xs text-destructive" role="alert">
                      {fieldErrors.name}
                    </p>
                  ) : null}
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="editAccStatus">Status</Label>
                  <Select
                    id="editAccStatus"
                    value={status}
                    onChange={(e) => setStatus(e.target.value as AccountStatus)}
                  >
                    <option value="active">active</option>
                    <option value="inactive">inactive</option>
                  </Select>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="editAccIndustry">Industry</Label>
                  <Input
                    id="editAccIndustry"
                    value={industry}
                    onChange={(e) => setIndustry(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="editAccWebsite">Website</Label>
                  <Input
                    id="editAccWebsite"
                    value={website}
                    onChange={(e) => setWebsite(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="editAccPhone">Phone</Label>
                  <Input
                    id="editAccPhone"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="editAccCurrency">Currency</Label>
                  <Input
                    id="editAccCurrency"
                    maxLength={3}
                    value={currency}
                    onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="editAccTaxReg">Tax Registration Type</Label>
                  <Select
                    id="editAccTaxReg"
                    value={taxRegType}
                    onChange={(e) => setTaxRegType(e.target.value)}
                  >
                    <option value="">Not specified</option>
                    {TAX_REGISTRATION_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </Select>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="editAccStateCode">GST State / UT Code</Label>
                  <Select
                    id="editAccStateCode"
                    value={stateCode}
                    onChange={(e) => setStateCode(e.target.value)}
                  >
                    <option value="">Not specified</option>
                    {INDIAN_GST_STATES.map((s) => (
                      <option key={s.code} value={s.code}>
                        {s.code} — {s.name}
                      </option>
                    ))}
                  </Select>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="editAccCountryCode">Country (ISO-2)</Label>
                  <Input
                    id="editAccCountryCode"
                    maxLength={2}
                    placeholder="IN"
                    value={countryCode}
                    onChange={(e) => setCountryCode(e.target.value.toUpperCase())}
                  />
                </div>
                <div className="space-y-1.5 md:col-span-2">
                  <Label htmlFor="editAccTaxId">Tax ID / GSTIN</Label>
                  <Input
                    id="editAccTaxId"
                    maxLength={64}
                    placeholder="27AAPFU0939F1ZV"
                    value={taxId}
                    onChange={(e) => setTaxId(e.target.value.toUpperCase())}
                  />
                  {gstinHint?.hint ? (
                    <p
                      className={
                        gstinHint.valid ? "text-xs text-success" : "text-xs text-danger"
                      }
                    >
                      {gstinHint.hint}
                    </p>
                  ) : null}
                </div>
              </CardContent>
              <CardFooter className="justify-end">
                <Button type="button" variant="outline" size="sm" onClick={() => setEditing(false)}>
                  Cancel
                </Button>
                <Button type="submit" size="sm" disabled={updateMutation.isPending}>
                  {updateMutation.isPending ? "Saving..." : "Save Changes"}
                </Button>
              </CardFooter>
            </form>
          </Card>
        ) : (
          <div className="grid gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 space-y-0 border-b border-border pb-4">
                <CardTitle>Company Profile</CardTitle>
                <CrmStatusBadge status={account.status} context="Company" />
              </CardHeader>
              <CardContent className="space-y-5 pt-5">
                <dl className="grid gap-4 text-sm sm:grid-cols-2">
                  <div>
                    <dt className="type-supporting">Industry</dt>
                    <dd className="mt-0.5 font-medium text-foreground">
                      {account.industry ?? "—"}
                    </dd>
                  </div>
                  <div>
                    <dt className="type-supporting">Website</dt>
                    <dd className="mt-0.5 break-all font-medium text-foreground">
                      {account.website ?? "—"}
                    </dd>
                  </div>
                  <div>
                    <dt className="type-supporting">Phone</dt>
                    <dd className="mt-0.5 font-medium text-foreground">{account.phone ?? "—"}</dd>
                  </div>
                  <div>
                    <dt className="type-supporting">Annual Revenue</dt>
                    <dd className="mt-0.5 font-mono font-medium tabular-nums text-foreground">
                      {account.annual_revenue
                        ? `${account.currency} ${account.annual_revenue}`
                        : account.currency}
                    </dd>
                  </div>
                  <div>
                    <dt className="type-supporting">Tax Registration</dt>
                    <dd className="mt-0.5 font-medium capitalize text-foreground">
                      {account.tax_registration_type ?? "—"}
                    </dd>
                  </div>
                  <div>
                    <dt className="type-supporting">Tax ID / GSTIN</dt>
                    <dd className="mt-0.5 font-mono font-medium text-foreground">
                      {account.tax_id ?? "—"}
                    </dd>
                  </div>
                  <div>
                    <dt className="type-supporting">State / Country</dt>
                    <dd className="mt-0.5 font-medium text-foreground">
                      {account.state_code || account.country_code
                        ? `${account.state_code ?? "—"} / ${account.country_code ?? "—"}`
                        : "—"}
                    </dd>
                  </div>
                </dl>

                {canReadTags ? (
                  <div className="space-y-2 border-t border-border pt-4">
                    <h3 className="type-table-header">Tags</h3>
                    <div className="flex flex-wrap gap-2">
                      {(tagsQuery.data ?? []).length === 0 ? (
                        <span className="type-supporting">No tags</span>
                      ) : (
                        (tagsQuery.data ?? []).map((tag) => (
                          <CrmTagChip
                            key={tag.id}
                            tag={tag}
                            onRemove={canUpdate ? () => void handleDetachTag(tag.id) : undefined}
                            removeDisabled={detachTagMutation.isPending}
                          />
                        ))
                      )}
                    </div>
                  </div>
                ) : null}
              </CardContent>
            </Card>

            {canReadContacts ? (
              <Card aria-label="Linked Contacts">
                <CardHeader>
                  <CardTitle>Linked Contacts</CardTitle>
                  <CardDescription>People associated with this company account.</CardDescription>
                </CardHeader>
                <CardContent>
                  {(contactsQuery.data?.items ?? []).length === 0 ? (
                    <p className="type-body text-muted-foreground">
                      No contacts are linked to this company yet.
                    </p>
                  ) : (
                    <ul className="space-y-2 text-sm">
                      {(contactsQuery.data?.items ?? []).map((contact) => (
                        <li
                          key={contact.id}
                          className="flex items-center justify-between gap-3 rounded-md border border-border bg-surface-subtle px-3.5 py-2.5"
                        >
                          <div className="min-w-0">
                            <Link
                              href={`/crm/contacts/${contact.id}`}
                              className="font-medium text-primary hover:underline"
                            >
                              {contact.first_name} {contact.last_name}
                            </Link>
                            <p className="type-supporting truncate">
                              {contact.email ?? contact.job_title ?? "Contact"}
                            </p>
                          </div>
                          {contact.is_primary ? <Badge variant="teal">Primary</Badge> : null}
                        </li>
                      ))}
                    </ul>
                  )}
                </CardContent>
              </Card>
            ) : null}
          </div>
        )}
        {account && <RecordTimelinePanel entityType="account" entityId={account.id} />}
      </div>

      <ConfirmDialog
        open={confirmDeleteOpen}
        onClose={() => {
          if (!deleteMutation.isPending) setConfirmDeleteOpen(false);
        }}
        onConfirm={() => void handleDelete()}
        title="Delete company"
        description={
          account
            ? `Are you sure you want to delete "${account.name}"? Companies with open deals or active contacts cannot be deleted.`
            : "Are you sure you want to delete this company?"
        }
        confirmLabel="Delete"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </CrmRouteGuard>
  );
}
