"use client";

import { Download, RotateCcw, Search } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";

import { CrmAccessDenied } from "@/components/crm/access-denied";
import { AgingDistributionChart } from "@/components/finance/aging-distribution-chart";
import { AgingDrilldownDrawer } from "@/components/finance/aging-drilldown-drawer";
import {
  AGING_ALL_BUCKETS,
  AGING_BUCKET_META,
  AGING_PERMS,
  formatAgingErrorMessage,
} from "@/components/finance/aging-helpers";
import { AgingReconciliationPanel } from "@/components/finance/aging-reconciliation-panel";
import { AgingSummaryCards } from "@/components/finance/aging-summary-cards";
import { AgingSummaryTable } from "@/components/finance/aging-summary-table";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { downloadCsvContent } from "@/components/finance/finance-helpers";
import { PageHeader } from "@/components/layout/page-header";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { DateInput } from "@/components/ui/date-input";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAgingSummary } from "@/hooks/use-aging";
import { useAllSuppliers } from "@/hooks/use-ap";
import { useAllCrmAccounts } from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import { useActiveTenantId } from "@/hooks/use-crm";
import { exportApAgingCsv, exportArAgingCsv } from "@/services/aging";
import { toast } from "@/stores/toast-store";
import type {
  AgingBucket,
  AgingDomain,
  AgingPartySummaryRead,
} from "@/types/aging";

const ALLOWED_LIMITS = new Set([25, 50, 100, 200]);

function isValidBucket(raw: string | null): raw is AgingBucket {
  return Boolean(raw && (AGING_ALL_BUCKETS as readonly string[]).includes(raw));
}

function isValidIsoDate(raw: string | null): raw is string {
  return Boolean(raw && /^\d{4}-\d{2}-\d{2}$/.test(raw));
}

function parseLimit(raw: string | null): number {
  const n = Number(raw);
  return ALLOWED_LIMITS.has(n) ? n : 50;
}

function parseOffset(raw: string | null): number {
  const n = Number(raw);
  return Number.isInteger(n) && n >= 0 ? n : 0;
}

function AgingReportsContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { hasPermission } = useAuth();
  const tenantId = useActiveTenantId();

  const canReadAr = hasPermission(AGING_PERMS.AR_READ);
  const canExportAr = hasPermission(AGING_PERMS.AR_EXPORT);
  const canReadAp = hasPermission(AGING_PERMS.AP_READ);
  const canExportAp = hasPermission(AGING_PERMS.AP_EXPORT);
  const canListCustomers = hasPermission(AGING_PERMS.CRM_ACCOUNTS_READ);
  const canListSuppliers = hasPermission(AGING_PERMS.SUPPLIERS_READ);

  const requestedTab = searchParams.get("tab");
  const activeTab: AgingDomain = useMemo(() => {
    if (requestedTab === "ar" || requestedTab === "ap") return requestedTab;
    return canReadAr ? "ar" : "ap";
  }, [requestedTab, canReadAr]);

  const canReadActive = activeTab === "ar" ? canReadAr : canReadAp;
  const canExportActive = activeTab === "ar" ? canExportAr : canExportAp;

  // Omit as_of_date when absent so backend derives org_today(settings_row).
  const rawAsOf = searchParams.get("as_of_date");
  const asOfDateParam = isValidIsoDate(rawAsOf) ? rawAsOf : undefined;
  const partyIdParam = searchParams.get("party_id") || undefined;
  const rawBucket = searchParams.get("bucket");
  const bucketParam = isValidBucket(rawBucket) ? rawBucket : undefined;
  const overdueOnlyParam = searchParams.get("overdue_only") === "1";
  const searchParam = searchParams.get("q") || undefined;
  const limitParam = parseLimit(searchParams.get("limit"));
  const offsetParam = parseOffset(searchParams.get("offset"));

  const [searchDraft, setSearchDraft] = useState(searchParam ?? "");
  const [selectedParty, setSelectedParty] =
    useState<AgingPartySummaryRead | null>(null);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<unknown>(null);
  const exportingRef = useRef(false);
  const prevTenantRef = useRef<string | null>(tenantId);

  useEffect(() => {
    setSearchDraft(searchParam ?? "");
  }, [searchParam]);

  // Reset selections, filters, and URL state when switching active organization.
  useEffect(() => {
    if (prevTenantRef.current && tenantId && prevTenantRef.current !== tenantId) {
      setSelectedParty(null);
      setExportError(null);
      setSearchDraft("");
      router.replace("/finance/aging");
    }
    prevTenantRef.current = tenantId;
  }, [tenantId, router]);

  const updateParams = useCallback(
    (patch: Record<string, string | undefined>, resetOffset = true) => {
      const next = new URLSearchParams(searchParams.toString());
      for (const [key, value] of Object.entries(patch)) {
        if (value === undefined || value === "") {
          next.delete(key);
        } else {
          next.set(key, value);
        }
      }
      if (resetOffset && !("offset" in patch)) {
        next.delete("offset");
      }
      const qs = next.toString();
      router.replace(qs ? `/finance/aging?${qs}` : "/finance/aging");
    },
    [router, searchParams]
  );

  const summaryParams = useMemo(() => {
    if (activeTab === "ar") {
      return {
        as_of_date: asOfDateParam,
        customer_id: partyIdParam,
        bucket: bucketParam,
        overdue_only: overdueOnlyParam || undefined,
        q: searchParam,
        limit: limitParam,
        offset: offsetParam,
      };
    }
    return {
      as_of_date: asOfDateParam,
      supplier_id: partyIdParam,
      bucket: bucketParam,
      overdue_only: overdueOnlyParam || undefined,
      q: searchParam,
      limit: limitParam,
      offset: offsetParam,
    };
  }, [
    activeTab,
    asOfDateParam,
    partyIdParam,
    bucketParam,
    overdueOnlyParam,
    searchParam,
    limitParam,
    offsetParam,
  ]);

  const summaryQuery = useAgingSummary(activeTab, summaryParams, canReadActive);
  const report = summaryQuery.data;

  // Reuse server-returned org-local date for inputs, drilldowns, and exports.
  const effectiveAsOfDate = asOfDateParam ?? report?.as_of_date;

  // Optional party selector lookup — only fetched if the user holds read access.
  const customersQuery = useAllCrmAccounts(
    {},
    activeTab === "ar" && canReadAr && canListCustomers
  );
  const suppliersQuery = useAllSuppliers(
    {},
    activeTab === "ap" && canReadAp && canListSuppliers
  );

  const hasFilters = Boolean(
    partyIdParam || bucketParam || overdueOnlyParam || searchParam
  );

  function handleTabChange(nextTab: AgingDomain) {
    setSelectedParty(null);
    setExportError(null);
    setSearchDraft("");
    const next = new URLSearchParams();
    next.set("tab", nextTab);
    if (asOfDateParam) {
      next.set("as_of_date", asOfDateParam);
    }
    router.replace(`/finance/aging?${next.toString()}`);
  }

  function handleClearFilters() {
    setSearchDraft("");
    setExportError(null);
    updateParams({
      party_id: undefined,
      bucket: undefined,
      overdue_only: undefined,
      q: undefined,
      offset: undefined,
    });
  }

  function handleSearchSubmit(e: React.FormEvent) {
    e.preventDefault();
    setExportError(null);
    updateParams({ q: searchDraft.trim() || undefined });
  }

  async function handleExportCsv() {
    if (!canExportActive || exportingRef.current) return;
    exportingRef.current = true;
    setExporting(true);
    setExportError(null);
    try {
      const exportFilters =
        activeTab === "ar"
          ? {
              as_of_date: effectiveAsOfDate,
              customer_id: partyIdParam,
              bucket: bucketParam,
              overdue_only: overdueOnlyParam || undefined,
              q: searchParam,
            }
          : {
              as_of_date: effectiveAsOfDate,
              supplier_id: partyIdParam,
              bucket: bucketParam,
              overdue_only: overdueOnlyParam || undefined,
              q: searchParam,
            };
      const csvText =
        activeTab === "ar"
          ? await exportArAgingCsv(exportFilters)
          : await exportApAgingCsv(exportFilters);
      const dateTag = effectiveAsOfDate ?? "latest";
      downloadCsvContent(`${activeTab}-aging-${dateTag}.csv`, csvText);
      toast({
        title: `Exported ${activeTab.toUpperCase()} aging CSV.`,
        variant: "success",
      });
    } catch (err) {
      setExportError(err);
    } finally {
      exportingRef.current = false;
      setExporting(false);
    }
  }

  const tabOptions = useMemo(() => {
    const opts: Array<{ value: AgingDomain; label: string }> = [];
    if (canReadAr) opts.push({ value: "ar", label: "AR Aging (Customers)" });
    if (canReadAp) opts.push({ value: "ap", label: "AP Aging (Suppliers)" });
    return opts;
  }, [canReadAr, canReadAp]);

  const parsedError = summaryQuery.isError
    ? formatAgingErrorMessage(
        summaryQuery.error,
        `Failed to load ${activeTab.toUpperCase()} aging report.`
      )
    : null;
  const parsedExportError = exportError
    ? formatAgingErrorMessage(exportError, "CSV export failed.")
    : null;

  return (
    <div className="space-y-6">
      <Breadcrumbs
        items={[
          { label: "Finance", href: "/finance" },
          { label: "Aging Reports" },
        ]}
      />

      <PageHeader
        title="Historical AR & AP Aging"
        description={
          report
            ? `Open balances and unapplied advances as of ${report.as_of_date} (${report.org_timezone}, ${report.currency}).`
            : "Historical subledger aging reconstructed from immutable posting and settlement records."
        }
        actions={
          canReadActive && canExportActive ? (
            <Button
              type="button"
              variant="secondary"
              disabled={exporting || summaryQuery.isLoading}
              className="min-h-[44px] sm:min-h-0"
              onClick={() => void handleExportCsv()}
            >
              <Download className="mr-1.5 h-4 w-4" aria-hidden="true" />
              {exporting ? "Exporting…" : "Export CSV"}
            </Button>
          ) : null
        }
      />

      {tabOptions.length > 0 ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <SegmentedControl<AgingDomain>
            label="Aging report domain"
            value={activeTab}
            options={tabOptions}
            onValueChange={handleTabChange}
          />
          {report ? (
            <p className="text-xs text-muted-foreground">
              Organization timezone:{" "}
              <span className="font-mono">{report.org_timezone}</span> ·
              Currency: <span className="font-mono">{report.currency}</span>
            </p>
          ) : null}
        </div>
      ) : null}

      {!canReadActive ? (
        <CrmAccessDenied
          title={
            activeTab === "ar" ? "AR Aging Report" : "AP Aging Report"
          }
          moduleLabel="Finance"
          requiredPermission={
            activeTab === "ar" ? AGING_PERMS.AR_READ : AGING_PERMS.AP_READ
          }
        />
      ) : (
        <>
          {/* Filter toolbar */}
          <Card>
            <CardContent className="space-y-4 p-4">
              <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-5">
                <div className="space-y-1.5">
                  <Label htmlFor="aging-as-of-date">As-of Date</Label>
                  <DateInput
                    id="aging-as-of-date"
                    value={effectiveAsOfDate ?? ""}
                    onChange={(e) => {
                      setExportError(null);
                      updateParams({
                        as_of_date: e.target.value || undefined,
                      });
                    }}
                  />
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="aging-bucket">Aging Bucket</Label>
                  <Select
                    id="aging-bucket"
                    value={bucketParam ?? ""}
                    onChange={(e) => {
                      setExportError(null);
                      updateParams({
                        bucket: e.target.value || undefined,
                      });
                    }}
                    className="min-h-[44px] sm:h-9 sm:min-h-0"
                  >
                    <option value="">All buckets</option>
                    {AGING_ALL_BUCKETS.map((b) => (
                      <option key={b} value={b}>
                        {AGING_BUCKET_META[b].label}
                      </option>
                    ))}
                  </Select>
                </div>

                {((activeTab === "ar" && canListCustomers) ||
                  (activeTab === "ap" && canListSuppliers)) && (
                  <div className="space-y-1.5">
                    <Label htmlFor="aging-party">
                      {activeTab === "ar" ? "Customer" : "Supplier"}
                    </Label>
                    <Select
                      id="aging-party"
                      value={partyIdParam ?? ""}
                      onChange={(e) => {
                        setExportError(null);
                        updateParams({
                          party_id: e.target.value || undefined,
                        });
                      }}
                      className="min-h-[44px] sm:h-9 sm:min-h-0"
                    >
                      <option value="">
                        All {activeTab === "ar" ? "customers" : "suppliers"}
                      </option>
                      {activeTab === "ar"
                        ? (customersQuery.data?.items ?? []).map((c) => (
                            <option key={c.id} value={c.id}>
                              {c.name}
                            </option>
                          ))
                        : (suppliersQuery.data?.items ?? []).map((s) => (
                            <option key={s.id} value={s.id}>
                              {s.name} ({s.code})
                            </option>
                          ))}
                    </Select>
                  </div>
                )}

                <form
                  onSubmit={handleSearchSubmit}
                  className="space-y-1.5 xl:col-span-2"
                >
                  <Label htmlFor="aging-search">Search</Label>
                  <div className="flex gap-2">
                    <Input
                      id="aging-search"
                      placeholder={
                        activeTab === "ar"
                          ? "Customer name, invoice #…"
                          : "Supplier name, code, bill #…"
                      }
                      value={searchDraft}
                      onChange={(e) => setSearchDraft(e.target.value)}
                      className="min-h-[44px] sm:h-9 sm:min-h-0"
                    />
                    <Button
                      type="submit"
                      variant="secondary"
                      className="min-h-[44px] shrink-0 sm:h-9 sm:min-h-0"
                    >
                      <Search className="mr-1.5 h-4 w-4" aria-hidden="true" />
                      Apply
                    </Button>
                  </div>
                </form>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-3">
                <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 text-sm text-foreground sm:min-h-0">
                  <input
                    type="checkbox"
                    checked={overdueOnlyParam}
                    onChange={(e) => {
                      setExportError(null);
                      updateParams({
                        overdue_only: e.target.checked ? "1" : undefined,
                      });
                    }}
                    className="h-4 w-4 rounded border-border-strong text-primary focus-visible:ring-2 focus-visible:ring-ring"
                  />
                  Overdue only (1+ days past due)
                </label>

                {hasFilters ? (
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    className="min-h-[44px] sm:min-h-0"
                    onClick={handleClearFilters}
                  >
                    <RotateCcw className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
                    Clear filters
                  </Button>
                ) : null}
              </div>
            </CardContent>
          </Card>

          {parsedExportError ? (
            <div
              role="alert"
              className="rounded-lg border border-danger/30 bg-danger-subtle px-4 py-3 text-sm text-danger"
            >
              <p className="font-medium">{parsedExportError.title}</p>
              <p className="mt-0.5 text-xs">{parsedExportError.detail}</p>
            </div>
          ) : null}

          {parsedError ? (
            <ErrorState
              title={parsedError.title}
              message={parsedError.detail}
              onRetry={() => void summaryQuery.refetch()}
            />
          ) : null}

          <AgingSummaryCards
            domain={activeTab}
            totals={report?.totals}
            currency={report?.currency}
            isLoading={summaryQuery.isLoading}
            isError={summaryQuery.isError}
            isFiltered={Boolean(report?.is_filtered ?? hasFilters)}
          />

          <AgingDistributionChart
            totals={report?.totals}
            currency={report?.currency}
            activeBucket={bucketParam}
            onSelectBucket={(nextBucket) => {
              setExportError(null);
              updateParams({ bucket: nextBucket });
            }}
            isLoading={summaryQuery.isLoading}
            isError={summaryQuery.isError}
          />

          {!summaryQuery.isError ? (
            <AgingSummaryTable
              domain={activeTab}
              items={report?.items ?? []}
              totals={report?.totals}
              currency={report?.currency}
              totalParties={report?.total_parties ?? 0}
              limit={limitParam}
              offset={offsetParam}
              isLoading={summaryQuery.isLoading}
              onPageChange={(nextOffset) =>
                updateParams({ offset: String(nextOffset) }, false)
              }
              onPageSizeChange={(nextLimit) =>
                updateParams({ limit: String(nextLimit), offset: undefined })
              }
              onSelectParty={(party) => setSelectedParty(party)}
            />
          ) : null}

          <AgingReconciliationPanel
            domain={activeTab}
            currency={report?.currency}
            reconciliation={report?.reconciliation}
            totals={report?.totals}
            isFiltered={Boolean(report?.is_filtered ?? hasFilters)}
            isLoading={summaryQuery.isLoading}
            isError={summaryQuery.isError}
            onClearFilters={handleClearFilters}
          />

          <p className="text-xs text-muted-foreground">
            Aging figures are derived from immutable posted subledger and
            settlement records in the organization&apos;s functional currency.
            Statutory reporting policies and tax treatments remain subject to
            qualified CA review.
          </p>

          <AgingDrilldownDrawer
            open={Boolean(selectedParty)}
            onClose={() => setSelectedParty(null)}
            domain={activeTab}
            party={selectedParty}
            asOfDate={effectiveAsOfDate}
            bucket={bucketParam}
            overdueOnly={overdueOnlyParam}
            searchQuery={searchParam}
          />
        </>
      )}
    </div>
  );
}

export default function AgingReportsPage() {
  return (
    <FinanceRouteGuard
      anyPermissions={[AGING_PERMS.AR_READ, AGING_PERMS.AP_READ]}
      title="Historical AR & AP Aging"
    >
      <Suspense
        fallback={
          <div className="space-y-4">
            <Skeleton className="h-10 w-64" />
            <Skeleton className="h-32 w-full" />
            <Skeleton className="h-64 w-full" />
          </div>
        }
      >
        <AgingReportsContent />
      </Suspense>
    </FinanceRouteGuard>
  );
}
