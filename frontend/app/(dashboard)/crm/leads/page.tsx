"use client";

import { Download, Plus, RefreshCw, Search, UserCheck } from "lucide-react";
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
  useClaimLead,
  useCrmOwners,
  useCrmTags,
  useLeadSources,
  useLeads,
} from "@/hooks/use-crm";
import { exportLeadsCsv, parseCrmApiError } from "@/services/crm";
import type { CrmLead, LeadListParams, LeadStatus } from "@/types/crm";

const PAGE_SIZE = 20;

const LEAD_STATUS_OPTIONS: readonly LeadStatus[] = [
  "new",
  "contacted",
  "qualified",
  "unqualified",
  "converted",
];

function formatMoney(value: string | null, currency: string): string {
  if (!value) return "—";
  const num = Number(value);
  if (Number.isNaN(num)) return `${currency} ${value}`;
  try {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency,
      maximumFractionDigits: 2,
    }).format(num);
  } catch {
    return `${currency} ${value}`;
  }
}

export default function CrmLeadsPage() {
  const { context, hasPermission } = useAuth();

  const canReadLeads = hasPermission("crm:leads:read");
  const canCreateLead = hasPermission("crm:leads:create");
  const canClaimLead = hasPermission("crm:leads:claim");
  const canExportLeads = hasPermission("crm:leads:export");

  const [searchDraft, setSearchDraft] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<LeadStatus | "">("");
  const [sourceFilter, setSourceFilter] = useState("");
  const [ownerFilter, setOwnerFilter] = useState("");
  const [tagFilter, setTagFilter] = useState("");
  const [unassignedOnly, setUnassignedOnly] = useState(false);
  const [sortBy, setSortBy] = useState<"created_at" | "updated_at" | "estimated_value">(
    "created_at"
  );
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [offset, setOffset] = useState(0);

  const [actionMessage, setActionMessage] = useState<{
    kind: "success" | "error";
    text: string;
  } | null>(null);
  const [claimingLeadId, setClaimingLeadId] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);

  const queryParams: LeadListParams = {
    status: statusFilter,
    source_id: sourceFilter || undefined,
    owner_membership_id: !unassignedOnly && ownerFilter ? ownerFilter : undefined,
    unassigned: unassignedOnly ? true : undefined,
    tag_id: tagFilter || undefined,
    q: searchQuery || undefined,
    sort_by: sortBy,
    sort_dir: sortDir,
    limit: PAGE_SIZE,
    offset,
  };

  const leadsQuery = useLeads(queryParams, canReadLeads);
  const sourcesQuery = useLeadSources(true, canReadLeads);
  const tagsQuery = useCrmTags(canReadLeads);
  const ownersQuery = useCrmOwners(canReadLeads);

  const claimMutation = useClaimLead();

  const sourceMap = new Map(
    (sourcesQuery.data ?? []).map((src) => [src.id, src.name])
  );
  const ownerMap = new Map(
    (ownersQuery.data ?? []).map((owner) => [owner.id, owner.display_name])
  );

  const myMembershipId = context?.active_organization?.membership_id ?? "";
  const visibleItems: CrmLead[] = leadsQuery.data?.items ?? [];
  const total = leadsQuery.data?.meta.total ?? 0;

  function resetPaginationAndApply(updater: () => void) {
    setOffset(0);
    updater();
  }

  function handleSearchSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    resetPaginationAndApply(() => setSearchQuery(searchDraft.trim()));
  }

  function clearFilters() {
    setSearchDraft("");
    setSearchQuery("");
    setStatusFilter("");
    setSourceFilter("");
    setOwnerFilter("");
    setTagFilter("");
    setUnassignedOnly(false);
    setSortBy("created_at");
    setSortDir("desc");
    setOffset(0);
  }

  async function handleClaim(leadId: string) {
    setActionMessage(null);
    setClaimingLeadId(leadId);
    try {
      const updated = await claimMutation.mutateAsync(leadId);
      setActionMessage({
        kind: "success",
        text: `Claimed lead ${updated.first_name} ${updated.last_name}.`,
      });
    } catch (error) {
      setActionMessage({
        kind: "error",
        text: parseCrmApiError(error, "Unable to claim lead.").summary,
      });
    } finally {
      setClaimingLeadId(null);
    }
  }

  async function handleExportCsv() {
    setActionMessage(null);
    setExporting(true);
    try {
      const csv = await exportLeadsCsv(queryParams);
      const blob = new Blob([`\uFEFF${csv}`], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "crm-leads.csv";
      document.body.appendChild(anchor);
      anchor.click();
      document.body.removeChild(anchor);
      URL.revokeObjectURL(url);
      setActionMessage({ kind: "success", text: "Exported visible leads to CSV." });
    } catch (error) {
      setActionMessage({
        kind: "error",
        text: parseCrmApiError(error, "Failed to export leads.").summary,
      });
    } finally {
      setExporting(false);
    }
  }

  function formatOwnerLabel(ownerId: string | null): string {
    if (!ownerId) return "Unassigned";
    if (ownerId === myMembershipId) return "Me";
    return ownerMap.get(ownerId) ?? `${ownerId.slice(0, 8)}...`;
  }

  const hasActiveFilters = Boolean(
    searchQuery || statusFilter || sourceFilter || ownerFilter || tagFilter || unassignedOnly
  );
  const startRow = total === 0 ? 0 : offset + 1;
  const endRow = Math.min(offset + visibleItems.length, total);

  return (
    <CrmRouteGuard permission="crm:leads:read" title="CRM Leads">
      <div className="space-y-6">
        <PageHeader
          title="CRM Leads"
          description="Prospect pipeline with visibility-scoped filtering, claim workflow, and CSV export."
          actions={
            <>
              {canExportLeads ? (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={handleExportCsv}
                  disabled={exporting}
                >
                  <Download className="h-4 w-4" aria-hidden="true" />
                  <span>{exporting ? "Exporting..." : "Export CSV"}</span>
                </Button>
              ) : null}
              {canCreateLead ? (
                <Button asChild size="sm">
                  <Link href="/crm/leads/new">
                    <Plus className="h-4 w-4" aria-hidden="true" />
                    <span>New Lead</span>
                  </Link>
                </Button>
              ) : null}
            </>
          }
        />

        {actionMessage ? (
          <div
            role="alert"
            aria-live="polite"
            className={
              actionMessage.kind === "error"
                ? "crm-alert-danger text-sm"
                : "crm-alert-success text-sm"
            }
          >
            {actionMessage.text}
          </div>
        ) : null}

        <section className="crm-surface space-y-4" aria-label="Lead Filters">
          <form
            onSubmit={handleSearchSubmit}
            className="grid min-w-0 gap-3 md:grid-cols-2 xl:grid-cols-6 [&>div]:min-w-0"
          >
            <div className="space-y-1.5 xl:col-span-2">
              <Label htmlFor="leadSearch">Search</Label>
              <div className="flex gap-2">
                <Input
                  id="leadSearch"
                  className="min-w-0"
                  type="search"
                  placeholder="Name, email, or company..."
                  value={searchDraft}
                  onChange={(e) => setSearchDraft(e.target.value)}
                />
                <Button type="submit" variant="secondary" size="sm" aria-label="Search leads">
                  <Search className="h-4 w-4" aria-hidden="true" />
                </Button>
              </div>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="leadStatusFilter">Status</Label>
              <select
                id="leadStatusFilter"
                value={statusFilter}
                onChange={(e) =>
                  resetPaginationAndApply(() =>
                    setStatusFilter(e.target.value as LeadStatus | "")
                  )
                }
                className="crm-focus-ring flex h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
              >
                <option value="">All statuses</option>
                {LEAD_STATUS_OPTIONS.map((status) => (
                  <option key={status} value={status}>
                    {status}
                  </option>
                ))}
              </select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="leadSourceFilter">Lead Source</Label>
              <select
                id="leadSourceFilter"
                value={sourceFilter}
                onChange={(e) =>
                  resetPaginationAndApply(() => setSourceFilter(e.target.value))
                }
                className="crm-focus-ring flex h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
              >
                <option value="">All sources</option>
                {(sourcesQuery.data ?? []).map((src) => (
                  <option key={src.id} value={src.id}>
                    {src.name}
                    {src.is_active ? "" : " (inactive)"}
                  </option>
                ))}
              </select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="leadOwnerFilter">Owner</Label>
              <select
                id="leadOwnerFilter"
                value={ownerFilter}
                disabled={unassignedOnly}
                onChange={(e) =>
                  resetPaginationAndApply(() => setOwnerFilter(e.target.value))
                }
                className="crm-focus-ring flex h-10 w-full rounded-md border border-input bg-background px-3 text-sm disabled:opacity-50"
              >
                <option value="">All visible owners</option>
                {myMembershipId ? (
                  <option value={myMembershipId}>Assigned to me</option>
                ) : null}
                {(ownersQuery.data ?? [])
                  .filter((owner) => owner.id !== myMembershipId)
                  .map((owner) => (
                    <option key={owner.id} value={owner.id}>
                      {owner.display_name}
                    </option>
                  ))}
              </select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="leadTagFilter">Tag</Label>
              <select
                id="leadTagFilter"
                value={tagFilter}
                onChange={(e) =>
                  resetPaginationAndApply(() => setTagFilter(e.target.value))
                }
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
          </form>

          <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-3">
            <div className="flex flex-wrap items-center gap-4">
              <label className="flex flex-wrap items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="crm-focus-ring"
                  checked={unassignedOnly}
                  onChange={(e) => {
                    const checked = e.target.checked;
                    resetPaginationAndApply(() => {
                      setUnassignedOnly(checked);
                      if (checked) {
                        setOwnerFilter("");
                      }
                    });
                  }}
                />
                <span>Unassigned only</span>
              </label>

              <div className="flex flex-wrap items-center gap-2 text-sm">
                <Label htmlFor="leadSortBy" className="text-xs text-muted-foreground">
                  Sort by
                </Label>
                <select
                  id="leadSortBy"
                  value={sortBy}
                  onChange={(e) =>
                    resetPaginationAndApply(() =>
                      setSortBy(
                        e.target.value as "created_at" | "updated_at" | "estimated_value"
                      )
                    )
                  }
                  className="h-8 rounded-md border border-input bg-background px-2 text-xs"
                >
                  <option value="created_at">Created date</option>
                  <option value="updated_at">Updated date</option>
                  <option value="estimated_value">Estimated value</option>
                </select>
                <select
                  aria-label="Sort direction"
                  value={sortDir}
                  onChange={(e) =>
                    resetPaginationAndApply(() =>
                      setSortDir(e.target.value as "asc" | "desc")
                    )
                  }
                  className="h-8 rounded-md border border-input bg-background px-2 text-xs"
                >
                  <option value="desc">Descending</option>
                  <option value="asc">Ascending</option>
                </select>
              </div>
            </div>

            {hasActiveFilters ? (
              <Button type="button" variant="ghost" size="sm" onClick={clearFilters}>
                Clear filters
              </Button>
            ) : null}
          </div>
        </section>

        {leadsQuery.isLoading ? (
          <div className="crm-surface space-y-3" aria-busy="true" aria-label="Loading leads">
            <p className="text-sm text-muted-foreground">Loading CRM leads...</p>
            <div className="h-10 animate-pulse rounded bg-muted" />
            <div className="h-10 animate-pulse rounded bg-muted" />
            <div className="h-10 animate-pulse rounded bg-muted" />
          </div>
        ) : leadsQuery.isError ? (
          <div className="crm-alert-danger flex items-center justify-between gap-4" role="alert">
            <span className="text-sm">
              {parseCrmApiError(leadsQuery.error, "Unable to load CRM leads.").summary}
            </span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void leadsQuery.refetch()}
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Retry</span>
            </Button>
          </div>
        ) : visibleItems.length === 0 ? (
          <section className="crm-surface space-y-3 text-center">
            <h2 className="text-base font-medium">No matching leads found</h2>
            <p className="text-sm text-muted-foreground">
              {hasActiveFilters
                ? "Try adjusting or clearing your filters to view more leads."
                : "Create your first lead or wait for inbound leads to appear."}
            </p>
            <div className="flex justify-center gap-2">
              {hasActiveFilters ? (
                <Button type="button" variant="outline" size="sm" onClick={clearFilters}>
                  Clear filters
                </Button>
              ) : null}
              {canCreateLead ? (
                <Button asChild size="sm">
                  <Link href="/crm/leads/new">Create Lead</Link>
                </Button>
              ) : null}
            </div>
          </section>
        ) : (
          <div className="crm-table-shell">
            <div className="overflow-x-auto" role="region" aria-label="Scrollable lead results" tabIndex={0}>
              <table className="w-full min-w-[44rem] text-left text-sm" aria-label="CRM Leads">
                <thead className="crm-table-head text-xs uppercase tracking-wide">
                  <tr>
                    <th scope="col" className="px-4 py-3">Lead</th>
                    <th scope="col" className="px-4 py-3">Company</th>
                    <th scope="col" className="px-4 py-3">Status</th>
                    <th scope="col" className="px-4 py-3">Source</th>
                    <th scope="col" className="px-4 py-3">Owner</th>
                    <th scope="col" className="px-4 py-3">Est. Value</th>
                    <th scope="col" className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleItems.map((lead) => {
                    const isUnassigned = lead.owner_membership_id === null;
                    const canClaimThis =
                      canClaimLead && isUnassigned && lead.status !== "converted";
                    return (
                      <tr key={lead.id} className="crm-table-row">
                        <td className="px-4 py-3">
                          <Link
                            href={`/crm/leads/${lead.id}`}
                            className="font-medium text-primary hover:underline"
                          >
                            {lead.first_name} {lead.last_name}
                          </Link>
                          {lead.email ? (
                            <p className="text-xs text-muted-foreground">{lead.email}</p>
                          ) : null}
                        </td>
                        <td className="px-4 py-3 text-muted-foreground">
                          {lead.company_name ?? "—"}
                        </td>
                        <td className="px-4 py-3">
                          <CrmStatusBadge status={lead.status} context="Lead" />
                        </td>
                        <td className="px-4 py-3 text-muted-foreground">
                          {lead.source_id ? (sourceMap.get(lead.source_id) ?? "Source") : "—"}
                        </td>
                        <td className="px-4 py-3 text-muted-foreground">
                          {formatOwnerLabel(lead.owner_membership_id)}
                        </td>
                        <td className="px-4 py-3 font-mono text-xs">
                          {formatMoney(lead.estimated_value, lead.currency)}
                        </td>
                        <td className="px-4 py-3 text-right">
                          <div className="flex justify-end gap-2">
                            {canClaimThis ? (
                              <Button
                                type="button"
                                variant="secondary"
                                size="sm"
                                disabled={claimingLeadId === lead.id}
                                onClick={() => void handleClaim(lead.id)}
                              >
                                <UserCheck className="h-3.5 w-3.5" aria-hidden="true" />
                                <span>
                                  {claimingLeadId === lead.id ? "Claiming..." : "Claim"}
                                </span>
                              </Button>
                            ) : null}
                            <Button asChild variant="outline" size="sm">
                              <Link href={`/crm/leads/${lead.id}`}>View</Link>
                            </Button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t px-4 py-3 text-xs text-muted-foreground">
              <span>
                Showing {startRow}–{endRow} of {total} leads
              </span>
              <div className="flex flex-wrap items-center gap-2">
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
