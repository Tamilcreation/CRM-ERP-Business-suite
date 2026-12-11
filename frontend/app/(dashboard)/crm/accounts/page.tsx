"use client";

import { Plus, RefreshCw, Search, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { CrmStatusBadge } from "@/components/crm/status-badge";
import { PageHeader } from "@/components/layout/page-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/hooks/use-auth";
import {
  useAccounts,
  useCreateAccount,
  useCrmTags,
  useDeleteAccount,
} from "@/hooks/use-crm";
import { parseCrmApiError } from "@/services/crm";
import type { AccountStatus } from "@/types/crm";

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

  const [feedback, setFeedback] = useState<{
    kind: "success" | "error";
    text: string;
  } | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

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
    setFeedback(null);
    setFieldErrors({});
    try {
      await createMutation.mutateAsync({
        name: name.trim(),
        industry: industry.trim() || null,
        website: website.trim() || null,
        phone: phone.trim() || null,
        annual_revenue: annualRevenue.trim() || null,
        currency: currency.trim() ? currency.trim().toUpperCase() : null,
      });
      setName("");
      setIndustry("");
      setWebsite("");
      setPhone("");
      setAnnualRevenue("");
      setCurrency("");
      setShowCreateForm(false);
      setFeedback({ kind: "success", text: "Company created." });
    } catch (error) {
      const parsed = parseCrmApiError(error, "Unable to create company.");
      setFeedback({ kind: "error", text: parsed.summary });
      setFieldErrors(parsed.fieldErrors);
    }
  }

  async function handleDelete(accountId: string, accountName: string) {
    setFeedback(null);
    try {
      await deleteMutation.mutateAsync(accountId);
      setFeedback({ kind: "success", text: `Deleted company "${accountName}".` });
    } catch (error) {
      setFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Unable to delete company.").summary,
      });
    }
  }

  const items = accountsQuery.data?.items ?? [];
  const total = accountsQuery.data?.meta.total ?? 0;
  const startRow = total === 0 ? 0 : offset + 1;
  const endRow = Math.min(offset + items.length, total);

  return (
    <CrmRouteGuard permission="crm:accounts:read" title="CRM Companies">
      <div className="space-y-6">
        <PageHeader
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

        {feedback ? (
          <div
            role="alert"
            aria-live="polite"
            className={
              feedback.kind === "error"
                ? "crm-alert-danger text-sm"
                : "crm-alert-success text-sm"
            }
          >
            {feedback.text}
          </div>
        ) : null}

        {showCreateForm && canCreate ? (
          <form onSubmit={handleCreate} className="crm-surface space-y-4" noValidate>
            <h2 className="text-base font-semibold">Create Company</h2>
            <div className="grid gap-4 md:grid-cols-3">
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
            </div>
            <div className="flex gap-2">
              <Button type="submit" size="sm" disabled={createMutation.isPending}>
                {createMutation.isPending ? "Creating..." : "Save Company"}
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setShowCreateForm(false)}
              >
                Cancel
              </Button>
            </div>
          </form>
        ) : null}

        <section className="crm-surface" aria-label="Company Filters">
          <form onSubmit={handleSearch} className="grid gap-3 md:grid-cols-4">
            <div className="space-y-1.5 md:col-span-2">
              <Label htmlFor="accountSearch">Search Companies</Label>
              <div className="flex gap-2">
                <Input
                  id="accountSearch"
                  type="search"
                  placeholder="Company name or industry..."
                  value={searchDraft}
                  onChange={(e) => setSearchDraft(e.target.value)}
                />
                <Button type="submit" variant="secondary" size="sm" aria-label="Search companies">
                  <Search className="h-4 w-4" aria-hidden="true" />
                </Button>
              </div>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="accountStatusFilter">Status</Label>
              <select
                id="accountStatusFilter"
                value={statusFilter}
                onChange={(e) => {
                  setOffset(0);
                  setStatusFilter(e.target.value as AccountStatus | "");
                }}
                className="crm-focus-ring flex h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
              >
                <option value="">All statuses</option>
                <option value="active">active</option>
                <option value="inactive">inactive</option>
              </select>
            </div>

            {canReadTags ? (
              <div className="space-y-1.5">
                <Label htmlFor="accountTagFilter">Tag</Label>
                <select
                  id="accountTagFilter"
                  value={tagFilter}
                  onChange={(e) => {
                    setOffset(0);
                    setTagFilter(e.target.value);
                  }}
                  className="crm-focus-ring flex h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                >
                  <option value="">All tags</option>
                  {(tagsQuery.data ?? []).map((tag) => (
                    <option key={tag.id} value={tag.id}>
                      {tag.name}
                    </option>
                  ))}
                </select>
              </div>
            ) : null}
          </form>
        </section>

        {accountsQuery.isLoading ? (
          <div className="crm-surface space-y-3" aria-busy="true">
            <p className="text-sm text-muted-foreground">Loading companies...</p>
            <div className="h-10 animate-pulse rounded bg-muted" />
          </div>
        ) : accountsQuery.isError ? (
          <div className="crm-alert-danger flex items-center justify-between gap-3 text-sm" role="alert">
            <span>
              {parseCrmApiError(accountsQuery.error, "Unable to load companies.").summary}
            </span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void accountsQuery.refetch()}
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Retry</span>
            </Button>
          </div>
        ) : items.length === 0 ? (
          <section className="crm-surface space-y-2 text-center">
            <h2 className="text-base font-medium">No companies found</h2>
            <p className="text-sm text-muted-foreground">
              Convert a lead or create a company directly to start managing accounts.
            </p>
          </section>
        ) : (
          <div className="crm-table-shell">
            <table className="w-full text-left text-sm" aria-label="CRM Companies">
              <thead className="crm-table-head text-xs uppercase tracking-wide">
                <tr>
                  <th scope="col" className="px-4 py-3">Company</th>
                  <th scope="col" className="px-4 py-3">Industry</th>
                  <th scope="col" className="px-4 py-3">Status</th>
                  <th scope="col" className="px-4 py-3">Currency</th>
                  <th scope="col" className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {items.map((account) => (
                  <tr key={account.id} className="crm-table-row">
                    <td className="px-4 py-3">
                      <Link
                        href={`/crm/accounts/${account.id}`}
                        className="font-medium text-primary hover:underline"
                      >
                        {account.name}
                      </Link>
                      {account.website ? (
                        <p className="text-xs text-muted-foreground">{account.website}</p>
                      ) : null}
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">
                      {account.industry ?? "—"}
                    </td>
                    <td className="px-4 py-3">
                      <CrmStatusBadge status={account.status} context="Company" />
                    </td>
                    <td className="px-4 py-3 font-mono text-xs">{account.currency}</td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex justify-end gap-2">
                        <Button asChild variant="outline" size="sm">
                          <Link href={`/crm/accounts/${account.id}`}>View</Link>
                        </Button>
                        {canDelete ? (
                          <Button
                            type="button"
                            variant="destructive"
                            size="sm"
                            aria-label={`Delete ${account.name}`}
                            disabled={deleteMutation.isPending}
                            onClick={() => void handleDelete(account.id, account.name)}
                          >
                            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Delete</span>
                          </Button>
                        ) : null}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            <div className="flex items-center justify-between border-t px-4 py-3 text-xs text-muted-foreground">
              <span>
                Showing {startRow}–{endRow} of {total} companies
              </span>
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                >
                  Previous
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={offset + PAGE_SIZE >= total}
                  onClick={() => setOffset(offset + PAGE_SIZE)}
                >
                  Next
                </Button>
              </div>
            </div>
          </div>
        )}
      </div>
    </CrmRouteGuard>
  );
}
