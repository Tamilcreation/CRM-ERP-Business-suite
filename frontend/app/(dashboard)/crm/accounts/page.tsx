"use client";

import { Building2, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { CrmStatusBadge } from "@/components/crm/status-badge";
import {
  checkGstinHint,
  INDIAN_GST_STATES,
  TAX_REGISTRATION_OPTIONS,
} from "@/components/finance/ar-helpers";
import { PageHeader } from "@/components/layout/page-header";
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
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog } from "@/components/ui/modal";
import { Pagination } from "@/components/ui/pagination";
import { SearchField } from "@/components/ui/search-field";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import {
  useAccounts,
  useCreateAccount,
  useCrmTags,
  useDeleteAccount,
} from "@/hooks/use-crm";
import { parseCrmApiError } from "@/services/crm";
import { toast } from "@/stores/toast-store";
import type { AccountStatus, CrmAccount } from "@/types/crm";

const PAGE_SIZE = 20;

export default function CrmAccountsPage() {
  const { hasPermission } = useAuth();
  const canRead = hasPermission("crm:accounts:read");
  const canCreate = hasPermission("crm:accounts:create");
  const canDelete = hasPermission("crm:accounts:delete");
  const canReadTags =
    canRead || hasPermission("crm:leads:read") || hasPermission("crm:tags:manage");

  const [searchDraft, setSearchDraft] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<AccountStatus | "">("");
  const [tagFilter, setTagFilter] = useState("");
  const [offset, setOffset] = useState(0);

  const [showCreateForm, setShowCreateForm] = useState(false);
  const [name, setName] = useState("");
  const [industry, setIndustry] = useState("");
  const [website, setWebsite] = useState("");
  const [phone, setPhone] = useState("");
  const [annualRevenue, setAnnualRevenue] = useState("");
  const [currency, setCurrency] = useState("");
  const [taxRegType, setTaxRegType] = useState("");
  const [taxId, setTaxId] = useState("");
  const [countryCode, setCountryCode] = useState("");
  const [stateCode, setStateCode] = useState("");
  const gstinHint =
    taxRegType === "registered" ? checkGstinHint(taxId, stateCode || null) : null;

  const [actionError, setActionError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [deleteTarget, setDeleteTarget] = useState<{ id: string; name: string } | null>(null);

  const accountsQuery = useAccounts(
    {
      q: searchQuery || undefined,
      status: statusFilter,
      tag_id: tagFilter || undefined,
      limit: PAGE_SIZE,
      offset,
    },
    canRead
  );
  const tagsQuery = useCrmTags(canRead && canReadTags);
  const createMutation = useCreateAccount();
  const deleteMutation = useDeleteAccount();

  function handleSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setOffset(0);
    setSearchQuery(searchDraft.trim());
  }

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setActionError(null);
    setStatusMessage(null);
    setFieldErrors({});
    try {
      await createMutation.mutateAsync({
        name: name.trim(),
        industry: industry.trim() || null,
        website: website.trim() || null,
        phone: phone.trim() || null,
        annual_revenue: annualRevenue.trim() || null,
        currency: currency.trim() ? currency.trim().toUpperCase() : null,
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
      setName("");
      setIndustry("");
      setWebsite("");
      setPhone("");
      setAnnualRevenue("");
      setCurrency("");
      setTaxRegType("");
      setTaxId("");
      setCountryCode("");
      setStateCode("");
      setShowCreateForm(false);
      setStatusMessage("Company created.");
      toast({ title: "Company created.", variant: "success" });
    } catch (error) {
      const parsed = parseCrmApiError(error, "Unable to create company.");
      setActionError(parsed.summary);
      setFieldErrors(parsed.fieldErrors);
    }
  }

  async function handleDeleteConfirm() {
    if (!deleteTarget) return;
    setActionError(null);
    setStatusMessage(null);
    try {
      await deleteMutation.mutateAsync(deleteTarget.id);
      const msg = `Deleted company "${deleteTarget.name}".`;
      setDeleteTarget(null);
      setStatusMessage(msg);
      toast({ title: msg, variant: "success" });
    } catch (error) {
      setDeleteTarget(null);
      setActionError(parseCrmApiError(error, "Unable to delete company.").summary);
    }
  }

  const items = accountsQuery.data?.items ?? [];
  const total = accountsQuery.data?.meta.total ?? 0;

  const columns: DataTableColumn<CrmAccount>[] = [
    {
      key: "company",
      header: "Company",
      cell: (account) => (
        <div className="min-w-0">
          <Link
            href={`/crm/accounts/${account.id}`}
            className="font-medium text-primary hover:underline"
          >
            {account.name}
          </Link>
          {account.website ? (
            <p className="type-supporting truncate">{account.website}</p>
          ) : null}
        </div>
      ),
    },
    {
      key: "industry",
      header: "Industry",
      className: "text-muted-foreground",
      cell: (account) => account.industry ?? "—",
    },
    {
      key: "status",
      header: "Status",
      cell: (account) => <CrmStatusBadge status={account.status} context="Company" />,
    },
    {
      key: "currency",
      header: "Currency",
      className: "font-mono text-xs tabular-nums",
      cell: (account) => account.currency,
    },
    {
      key: "actions",
      header: "Actions",
      align: "right",
      cell: (account) => (
        <div className="flex justify-end gap-2">
          <Button asChild variant="outline" size="sm">
            <Link href={`/crm/accounts/${account.id}`}>View</Link>
          </Button>
          {canDelete ? (
            <Button
              type="button"
              variant="danger"
              size="sm"
              aria-label={`Delete ${account.name}`}
              disabled={deleteMutation.isPending}
              onClick={() => setDeleteTarget({ id: account.id, name: account.name })}
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Delete</span>
            </Button>
          ) : null}
        </div>
      ),
    },
  ];

  return (
    <CrmRouteGuard permission="crm:accounts:read" title="CRM Companies">
      <div className="space-y-6">
        <PageHeader
          breadcrumbs={
            <Breadcrumbs items={[{ label: "CRM", href: "/crm/deals" }, { label: "Companies" }]} />
          }
          title="CRM Companies"
          description="Manage customer accounts, business profiles, and linked contacts."
          actions={
            canCreate ? (
              <Button
                type="button"
                size="sm"
                onClick={() => setShowCreateForm((prev) => !prev)}
              >
                <Plus className="h-4 w-4" aria-hidden="true" />
                <span>{showCreateForm ? "Hide Form" : "New Company"}</span>
              </Button>
            ) : null
          }
        />

        {statusMessage ? (
          <p className="sr-only" role="status" aria-live="polite">
            {statusMessage}
          </p>
        ) : null}

        {actionError ? <ErrorState title="" message={actionError} /> : null}

        {showCreateForm && canCreate ? (
          <Card>
            <form onSubmit={handleCreate} noValidate>
              <CardHeader>
                <CardTitle>Create Company</CardTitle>
                <CardDescription>Register a customer organization and billing currency.</CardDescription>
              </CardHeader>
              <CardContent className="grid gap-4 md:grid-cols-3">
                <div className="space-y-1.5">
                  <Label htmlFor="accountName">Company Name *</Label>
                  <Input
                    id="accountName"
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
                  <Label htmlFor="accountIndustry">Industry</Label>
                  <Input
                    id="accountIndustry"
                    value={industry}
                    onChange={(e) => setIndustry(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="accountWebsite">Website</Label>
                  <Input
                    id="accountWebsite"
                    value={website}
                    placeholder="https://company.example"
                    onChange={(e) => setWebsite(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="accountPhone">Phone</Label>
                  <Input
                    id="accountPhone"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="accountRevenue">Annual Revenue</Label>
                  <Input
                    id="accountRevenue"
                    type="number"
                    min="0"
                    step="0.01"
                    value={annualRevenue}
                    onChange={(e) => setAnnualRevenue(e.target.value)}
                    className="tabular-nums"
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="accountCurrency">Currency (ISO 4217)</Label>
                  <Input
                    id="accountCurrency"
                    maxLength={3}
                    placeholder="Org default"
                    value={currency}
                    aria-invalid={Boolean(fieldErrors.currency)}
                    onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                  />
                  {fieldErrors.currency ? (
                    <p className="text-xs text-destructive" role="alert">
                      {fieldErrors.currency}
                    </p>
                  ) : null}
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="accountTaxReg">Tax Registration Type</Label>
                  <Select
                    id="accountTaxReg"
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
                  <Label htmlFor="accountStateCode">GST State / UT Code</Label>
                  <Select
                    id="accountStateCode"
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
                  <Label htmlFor="accountCountryCode">Country (ISO-2)</Label>
                  <Input
                    id="accountCountryCode"
                    maxLength={2}
                    placeholder="IN"
                    value={countryCode}
                    onChange={(e) => setCountryCode(e.target.value.toUpperCase())}
                  />
                </div>
                <div className="space-y-1.5 md:col-span-2">
                  <Label htmlFor="accountTaxId">Tax ID / GSTIN</Label>
                  <Input
                    id="accountTaxId"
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
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setShowCreateForm(false)}
                >
                  Cancel
                </Button>
                <Button type="submit" size="sm" disabled={createMutation.isPending}>
                  {createMutation.isPending ? "Creating..." : "Save Company"}
                </Button>
              </CardFooter>
            </form>
          </Card>
        ) : null}

        <FilterToolbar label="Company Filters">
          <form onSubmit={handleSearch} className="grid w-full gap-3 md:grid-cols-4">
            <div className="space-y-1.5 md:col-span-2">
              <Label htmlFor="accountSearch">Search Companies</Label>
              <div className="flex gap-2">
                <SearchField
                  id="accountSearch"
                  placeholder="Company name or industry..."
                  value={searchDraft}
                  onChange={(e) => setSearchDraft(e.target.value)}
                  onClear={
                    searchDraft || searchQuery
                      ? () => {
                          setSearchDraft("");
                          setOffset(0);
                          setSearchQuery("");
                        }
                      : undefined
                  }
                />
                <Button type="submit" variant="secondary" size="sm" aria-label="Search companies">
                  Search
                </Button>
              </div>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="accountStatusFilter">Status</Label>
              <Select
                id="accountStatusFilter"
                value={statusFilter}
                onChange={(e) => {
                  setOffset(0);
                  setStatusFilter(e.target.value as AccountStatus | "");
                }}
              >
                <option value="">All statuses</option>
                <option value="active">active</option>
                <option value="inactive">inactive</option>
              </Select>
            </div>

            {canReadTags ? (
              <div className="space-y-1.5">
                <Label htmlFor="accountTagFilter">Tag</Label>
                <Select
                  id="accountTagFilter"
                  value={tagFilter}
                  onChange={(e) => {
                    setOffset(0);
                    setTagFilter(e.target.value);
                  }}
                >
                  <option value="">All tags</option>
                  {(tagsQuery.data ?? []).map((tag) => (
                    <option key={tag.id} value={tag.id}>
                      {tag.name}
                    </option>
                  ))}
                </Select>
              </div>
            ) : null}
          </form>
        </FilterToolbar>

        {accountsQuery.isLoading ? (
          <Card aria-busy="true" aria-label="Loading companies">
            <CardContent className="space-y-3 pt-5">
              <p className="sr-only">Loading companies...</p>
              <Skeleton className="h-9 w-full" />
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </CardContent>
          </Card>
        ) : accountsQuery.isError ? (
          <ErrorState
            title=""
            message={parseCrmApiError(accountsQuery.error, "Unable to load companies.").summary}
            onRetry={() => void accountsQuery.refetch()}
            retryLabel="Retry"
          />
        ) : (
          <DataTable
            ariaLabel="CRM Companies"
            scrollRegionLabel="Scrollable company results"
            columns={columns}
            rows={items}
            rowKey={(account) => account.id}
            minWidthClassName="min-w-[40rem]"
            emptyState={
              <EmptyState
                icon={<Building2 className="h-5 w-5" />}
                title="No companies found"
                description="Convert a lead or create a company directly to start managing accounts."
                action={
                  canCreate ? (
                    <Button type="button" size="sm" onClick={() => setShowCreateForm(true)}>
                      <Plus className="h-4 w-4" aria-hidden="true" />
                      <span>New Company</span>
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
                  itemLabel="companies"
                  onOffsetChange={setOffset}
                />
              ) : undefined
            }
          />
        )}
      </div>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => {
          if (!deleteMutation.isPending) setDeleteTarget(null);
        }}
        onConfirm={() => void handleDeleteConfirm()}
        title="Delete company"
        description={
          deleteTarget
            ? `Are you sure you want to delete "${deleteTarget.name}"? Companies with open deals or active contacts cannot be deleted.`
            : "Are you sure you want to delete this company?"
        }
        confirmLabel="Delete"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </CrmRouteGuard>
  );
}
