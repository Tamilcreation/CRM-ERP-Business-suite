"use client";

import { Download, Plus, Users, UserCheck } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { CrmStatusBadge } from "@/components/crm/status-badge";
import { PageHeader } from "@/components/layout/page-header";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Label } from "@/components/ui/label";
import { Pagination } from "@/components/ui/pagination";
import { SearchField } from "@/components/ui/search-field";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import {
  useClaimLead,
  useCrmOwners,
  useCrmTags,
  useLeadSources,
  useLeads,
} from "@/hooks/use-crm";
import { exportLeadsCsv, parseCrmApiError } from "@/services/crm";
import { toast } from "@/stores/toast-store";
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

  const [actionError, setActionError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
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

  const sourceMap = new Map((sourcesQuery.data ?? []).map((src) => [src.id, src.name]));
  const ownerMap = new Map((ownersQuery.data ?? []).map((owner) => [owner.id, owner.display_name]));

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
    setActionError(null);
    setStatusMessage(null);
    setClaimingLeadId(leadId);
    try {
      const updated = await claimMutation.mutateAsync(leadId);
      const msg = `Claimed lead ${updated.first_name} ${updated.last_name}.`;
      setStatusMessage(msg);
      toast({ title: msg, variant: "success" });
    } catch (error) {
      setActionError(parseCrmApiError(error, "Unable to claim lead.").summary);
    } finally {
      setClaimingLeadId(null);
    }
  }

  async function handleExportCsv() {
    setActionError(null);
    setStatusMessage(null);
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
      const msg = "Exported visible leads to CSV.";
      setStatusMessage(msg);
      toast({ title: msg, variant: "success" });
    } catch (error) {
      setActionError(parseCrmApiError(error, "Failed to export leads.").summary);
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

  const columns: DataTableColumn<CrmLead>[] = [
    {
      key: "lead",
      header: "Lead",
      cell: (lead) => (
        <div className="min-w-0">
          <Link
            href={`/crm/leads/${lead.id}`}
            className="font-medium text-primary hover:underline"
          >
            {lead.first_name} {lead.last_name}
          </Link>
          {lead.email ? (
            <p className="type-supporting truncate">{lead.email}</p>
          ) : null}
        </div>
      ),
    },
    {
      key: "company",
      header: "Company",
      className: "text-muted-foreground",
      cell: (lead) => lead.company_name ?? "—",
    },
    {
      key: "status",
      header: "Status",
      cell: (lead) => <CrmStatusBadge status={lead.status} context="Lead" />,
    },
    {
      key: "source",
      header: "Source",
      className: "text-muted-foreground",
      cell: (lead) => (lead.source_id ? (sourceMap.get(lead.source_id) ?? "Source") : "—"),
    },
    {
      key: "owner",
      header: "Owner",
      className: "text-muted-foreground",
      cell: (lead) => formatOwnerLabel(lead.owner_membership_id),
    },
    {
      key: "estimated_value",
      header: "Est. Value",
      className: "font-mono text-xs tabular-nums whitespace-nowrap",
      cell: (lead) => formatMoney(lead.estimated_value, lead.currency),
    },
    {
      key: "actions",
      header: "Actions",
      align: "right",
      cell: (lead) => {
        const isUnassigned = lead.owner_membership_id === null;
        const canClaimThis = canClaimLead && isUnassigned && lead.status !== "converted";
        return (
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
                <span>{claimingLeadId === lead.id ? "Claiming..." : "Claim"}</span>
              </Button>
            ) : null}
            <Button asChild variant="outline" size="sm">
              <Link href={`/crm/leads/${lead.id}`}>View</Link>
            </Button>
          </div>
        );
      },
    },
  ];

  return (
    <CrmRouteGuard permission="crm:leads:read" title="CRM Leads">
      <div className="space-y-6">
        <PageHeader
          breadcrumbs={
            <Breadcrumbs items={[{ label: "CRM", href: "/crm/deals" }, { label: "Leads" }]} />
          }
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

        {statusMessage ? (
          <p className="sr-only" role="status" aria-live="polite">
            {statusMessage}
          </p>
        ) : null}

        {actionError ? <ErrorState title="" message={actionError} /> : null}

        <FilterToolbar label="Lead Filters">
          <div className="w-full space-y-4">
            <form
              onSubmit={handleSearchSubmit}
              className="grid min-w-0 gap-3 md:grid-cols-2 xl:grid-cols-6 [&>div]:min-w-0"
            >
              <div className="space-y-1.5 xl:col-span-2">
                <Label htmlFor="leadSearch">Search</Label>
                <div className="flex gap-2">
                  <SearchField
                    id="leadSearch"
                    placeholder="Name, email, or company..."
                    value={searchDraft}
                    onChange={(e) => setSearchDraft(e.target.value)}
                    onClear={
                      searchDraft || searchQuery
                        ? () => {
                            setSearchDraft("");
                            resetPaginationAndApply(() => setSearchQuery(""));
                          }
                        : undefined
                    }
                  />
                  <Button type="submit" variant="secondary" size="sm" aria-label="Search leads">
                    Search
                  </Button>
                </div>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="leadStatusFilter">Status</Label>
                <Select
                  id="leadStatusFilter"
                  value={statusFilter}
                  onChange={(e) =>
                    resetPaginationAndApply(() =>
                      setStatusFilter(e.target.value as LeadStatus | "")
                    )
                  }
                >
                  <option value="">All statuses</option>
                  {LEAD_STATUS_OPTIONS.map((status) => (
                    <option key={status} value={status}>
                      {status}
                    </option>
                  ))}
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="leadSourceFilter">Lead Source</Label>
                <Select
                  id="leadSourceFilter"
                  value={sourceFilter}
                  onChange={(e) =>
                    resetPaginationAndApply(() => setSourceFilter(e.target.value))
                  }
                >
                  <option value="">All sources</option>
                  {(sourcesQuery.data ?? []).map((src) => (
                    <option key={src.id} value={src.id}>
                      {src.name}
                      {src.is_active ? "" : " (inactive)"}
                    </option>
                  ))}
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="leadOwnerFilter">Owner</Label>
                <Select
                  id="leadOwnerFilter"
                  value={ownerFilter}
                  disabled={unassignedOnly}
                  onChange={(e) =>
                    resetPaginationAndApply(() => setOwnerFilter(e.target.value))
                  }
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
                </Select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="leadTagFilter">Tag</Label>
                <Select
                  id="leadTagFilter"
                  value={tagFilter}
                  onChange={(e) =>
                    resetPaginationAndApply(() => setTagFilter(e.target.value))
                  }
                >
                  <option value="">All tags</option>
                  {(tagsQuery.data ?? []).map((tag) => (
                    <option key={tag.id} value={tag.id}>
                      {tag.name}
                    </option>
                  ))}
                </Select>
              </div>
            </form>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-3">
              <div className="flex flex-wrap items-center gap-4">
                <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 text-sm text-foreground sm:min-h-0">
                  <input
                    type="checkbox"
                    className="h-4 w-4 rounded border-border-strong accent-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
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
                  <Label htmlFor="leadSortBy" className="type-supporting">
                    Sort by
                  </Label>
                  <div className="w-40">
                    <Select
                      id="leadSortBy"
                      value={sortBy}
                      onChange={(e) =>
                        resetPaginationAndApply(() =>
                          setSortBy(
                            e.target.value as "created_at" | "updated_at" | "estimated_value"
                          )
                        )
                      }
                    >
                      <option value="created_at">Created date</option>
                      <option value="updated_at">Updated date</option>
                      <option value="estimated_value">Estimated value</option>
                    </Select>
                  </div>
                  <div className="w-36">
                    <Select
                      aria-label="Sort direction"
                      value={sortDir}
                      onChange={(e) =>
                        resetPaginationAndApply(() =>
                          setSortDir(e.target.value as "asc" | "desc")
                        )
                      }
                    >
                      <option value="desc">Descending</option>
                      <option value="asc">Ascending</option>
                    </Select>
                  </div>
                </div>
              </div>

              {hasActiveFilters ? (
                <Button type="button" variant="ghost" size="sm" onClick={clearFilters}>
                  Clear filters
                </Button>
              ) : null}
            </div>
          </div>
        </FilterToolbar>

        {leadsQuery.isLoading ? (
          <Card aria-busy="true" aria-label="Loading leads">
            <CardContent className="space-y-3 pt-5">
              <p className="sr-only">Loading CRM leads...</p>
              <Skeleton className="h-9 w-full" />
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </CardContent>
          </Card>
        ) : leadsQuery.isError ? (
          <ErrorState
            title=""
            message={parseCrmApiError(leadsQuery.error, "Unable to load CRM leads.").summary}
            onRetry={() => void leadsQuery.refetch()}
            retryLabel="Retry"
          />
        ) : (
          <DataTable
            ariaLabel="CRM Leads"
            scrollRegionLabel="Scrollable lead results"
            columns={columns}
            rows={visibleItems}
            rowKey={(lead) => lead.id}
            emptyState={
              <EmptyState
                icon={<Users className="h-5 w-5" />}
                title="No matching leads found"
                description={
                  hasActiveFilters
                    ? "Try adjusting or clearing your filters to view more leads."
                    : "Create your first lead or wait for inbound leads to appear."
                }
                action={
                  <>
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
                  </>
                }
              />
            }
            minWidthClassName="min-w-[44rem]"
            footer={
              total > 0 ? (
                <Pagination
                  total={total}
                  offset={offset}
                  limit={PAGE_SIZE}
                  visibleCount={visibleItems.length}
                  itemLabel="leads"
                  onOffsetChange={setOffset}
                />
              ) : undefined
            }
          />
        )}
      </div>
    </CrmRouteGuard>
  );
}
