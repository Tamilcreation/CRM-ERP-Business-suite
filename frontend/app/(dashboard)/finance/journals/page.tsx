"use client";

import { Download, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState, type FormEvent } from "react";

import {
  FINANCE_PERMS,
  FinanceFeedback,
  JournalStatusBadge,
  computeJournalTotalsExact,
  downloadCsvContent,
} from "@/components/finance/finance-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import {
  JournalLinesEditor,
  createEmptyJournalLine,
  type JournalDraftLine,
} from "@/components/finance/journal-lines-editor";
import { PageHeader } from "@/components/layout/page-header";
import { formatMoney, useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { DateInput } from "@/components/ui/date-input";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Modal } from "@/components/ui/modal";
import { Pagination } from "@/components/ui/pagination";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import {
  useCreateJournal,
  useFinanceAccounts,
  useFinanceJournals,
  useFinanceSettings,
} from "@/hooks/use-finance";
import { exportJournalsCsv } from "@/services/finance";
import { toast } from "@/stores/toast-store";
import type { JournalEntryKind, JournalEntryStatus } from "@/types/finance";

const PAGE_LIMIT = 25;

export default function JournalsPage() {
  const router = useRouter();
  const { hasPermission } = useAuth();
  const canCreate = hasPermission(FINANCE_PERMS.JOURNALS_CREATE);
  const canExport = hasPermission(FINANCE_PERMS.JOURNALS_EXPORT);
  const canReadSettings = hasPermission(FINANCE_PERMS.SETTINGS_READ);
  const canReadAccounts = hasPermission(FINANCE_PERMS.ACCOUNTS_READ);

  const [statusFilter, setStatusFilter] = useState<string>("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [errorObj, setErrorObj] = useState<unknown>(null);

  const [createOpen, setCreateOpen] = useState(false);
  const [postingDate, setPostingDate] = useState(() =>
    new Date().toISOString().slice(0, 10)
  );
  const [entryKind, setEntryKind] = useState<JournalEntryKind>("manual");
  const [description, setDescription] = useState("");
  const [reference, setReference] = useState("");
  const [lines, setLines] = useState<JournalDraftLine[]>([
    createEmptyJournalLine("new-1"),
    createEmptyJournalLine("new-2"),
  ]);

  const settingsQuery = useFinanceSettings(canReadSettings);
  const accountsQuery = useFinanceAccounts(
    { is_group: false, is_active: true, limit: 100 },
    canReadAccounts
  );
  const journalsQuery = useFinanceJournals({
    status: (statusFilter || undefined) as JournalEntryStatus | undefined,
    from_date: fromDate || undefined,
    to_date: toDate || undefined,
    q: searchQuery.trim() || undefined,
    limit: PAGE_LIMIT,
    offset,
  });

  const createMutation = useCreateJournal();
  const createIntent = useIdempotencyIntent();

  const leafAccounts = useMemo(
    () => accountsQuery.data?.items ?? [],
    [accountsQuery.data?.items]
  );
  const functionalCurrency =
    settingsQuery.data?.gl_functional_currency ?? "USD";
  const balance = computeJournalTotalsExact(lines);

  async function handleExport() {
    setErrorObj(null);
    setExporting(true);
    try {
      const csv = await exportJournalsCsv({
        status: (statusFilter || undefined) as JournalEntryStatus | undefined,
        from_date: fromDate || undefined,
        to_date: toDate || undefined,
      });
      downloadCsvContent("journals.csv", csv);
      toast({ title: "Journals CSV exported.", variant: "success" });
    } catch (err) {
      setErrorObj(err);
    } finally {
      setExporting(false);
    }
  }

  async function handleCreateSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorObj(null);
    if (
      balance.hasInvalidAmount ||
      balance.hasLineOverflow ||
      balance.hasTotalOverflow ||
      balance.hasDualOrZeroLine
    ) {
      setErrorObj(
        new Error("Fix invalid or overflowing journal line amounts before saving.")
      );
      return;
    }
    if (lines.some((ln) => !ln.account_id)) {
      setErrorObj(new Error("Select a leaf account on every journal line."));
      return;
    }
    try {
      const created = await createIntent.runOnce((idempotencyKey) =>
        createMutation.mutateAsync({
          payload: {
            posting_date: postingDate,
            entry_kind: entryKind,
            description: description.trim(),
            reference: reference.trim() || null,
            lines: lines.map((ln) => ({
              account_id: ln.account_id,
              debit_amount: ln.debit_amount.trim() || "0.00",
              credit_amount: ln.credit_amount.trim() || "0.00",
              memo: ln.memo.trim() || null,
            })),
          },
          idempotencyKey,
        })
      );
      if (created) {
        toast({ title: `Draft ${created.entry_number} created.`, variant: "success" });
        setCreateOpen(false);
        router.push(`/finance/journals/${created.id}`);
      }
    } catch (err) {
      setErrorObj(err);
    }
  }

  const items = journalsQuery.data?.items ?? [];
  const total = journalsQuery.data?.meta.total ?? 0;

  return (
    <FinanceRouteGuard
      permission={FINANCE_PERMS.JOURNALS_READ}
      title="Journal Entries"
    >
      <div className="space-y-6">
        <Breadcrumbs
          items={[
            { label: "Finance", href: "/finance" },
            { label: "Journal Entries" },
          ]}
        />
        <PageHeader
          title="Journal Entries"
          description="Manual and opening-balance double-entry journals. Posted and reversed entries are immutable."
          actions={
            <div className="flex flex-wrap items-center gap-2">
              {canExport ? (
                <Button
                  type="button"
                  variant="outline"
                  className="min-h-[44px] sm:min-h-0"
                  disabled={exporting}
                  onClick={() => void handleExport()}
                >
                  <Download className="mr-1.5 h-4 w-4" />
                  {exporting ? "Exporting..." : "Export CSV"}
                </Button>
              ) : null}
              {canCreate ? (
                <Button
                  type="button"
                  className="min-h-[44px] sm:min-h-0"
                  onClick={() => {
                    createIntent.resetKey();
                    setErrorObj(null);
                    setDescription("");
                    setReference("");
                    setEntryKind("manual");
                    setLines([
                      createEmptyJournalLine("new-1"),
                      createEmptyJournalLine("new-2"),
                    ]);
                    setCreateOpen(true);
                  }}
                >
                  <Plus className="mr-1.5 h-4 w-4" />
                  New Journal Entry
                </Button>
              ) : null}
            </div>
          }
        />

        <FinanceFeedback
          error={errorObj}
          fallback="Journal action failed."
          onReload={() => {
            setErrorObj(null);
            void journalsQuery.refetch();
          }}
        />

        <Card>
          <CardContent className="flex flex-wrap items-center gap-3 p-4">
            <div className="relative min-w-[200px] flex-1">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={searchQuery}
                onChange={(e) => {
                  setSearchQuery(e.target.value);
                  setOffset(0);
                }}
                placeholder="Search number, description, or reference..."
                aria-label="Search journals"
                className="min-h-[44px] pl-9 sm:min-h-0"
              />
            </div>
            <Select
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setOffset(0);
              }}
              aria-label="Filter by status"
              className="min-h-[44px] w-full sm:min-h-0 sm:w-40"
            >
              <option value="">All statuses</option>
              <option value="draft">Draft</option>
              <option value="posted">Posted</option>
              <option value="reversed">Reversed</option>
            </Select>
            <DateInput
              value={fromDate}
              aria-label="From date"
              onChange={(e) => {
                setFromDate(e.target.value);
                setOffset(0);
              }}
              className="min-h-[44px] sm:min-h-0"
            />
            <DateInput
              value={toDate}
              aria-label="To date"
              onChange={(e) => {
                setToDate(e.target.value);
                setOffset(0);
              }}
              className="min-h-[44px] sm:min-h-0"
            />
          </CardContent>
        </Card>

        {journalsQuery.isLoading ? (
          <Skeleton className="h-64 w-full" />
        ) : journalsQuery.isError ? (
          <ErrorState
            title="Unable to load journal entries"
            message={
              journalsQuery.error instanceof Error
                ? journalsQuery.error.message
                : "Failed to load journal entries."
            }
            onRetry={() => void journalsQuery.refetch()}
          />
        ) : items.length === 0 ? (
          <EmptyState
            title="No journal entries found"
            description="Create a manual or opening-balance draft journal to get started."
          />
        ) : (
          <Card>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] text-left text-sm">
                <thead className="border-b border-border bg-surface-subtle text-xs font-medium uppercase tracking-wide text-muted-foreground">
                  <tr>
                    <th className="px-4 py-3">Entry #</th>
                    <th className="px-4 py-3">Posting Date</th>
                    <th className="px-4 py-3">Description</th>
                    <th className="px-4 py-3">Source</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3 text-right">Total Debit</th>
                    <th className="px-4 py-3 text-right">Total Credit</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {items.map((je) => (
                    <tr key={je.id} className="hover:bg-surface-subtle/60">
                      <td className="px-4 py-3 font-mono text-xs font-semibold tabular-nums">
                        <Link
                          href={`/finance/journals/${je.id}`}
                          className="text-brand hover:underline"
                        >
                          {je.entry_number}
                        </Link>
                      </td>
                      <td className="px-4 py-3 tabular-nums text-muted-foreground">
                        {je.posting_date}
                      </td>
                      <td className="max-w-[260px] truncate px-4 py-3 text-foreground">
                        {je.description}
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant="outline" className="capitalize">
                          {je.source_module.replace(/_/g, " ")}
                        </Badge>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-1.5">
                          <JournalStatusBadge status={je.status} />
                          {je.status === "draft" && !je.is_balanced ? (
                            <Badge variant="danger">Unbalanced</Badge>
                          ) : null}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-right font-medium tabular-nums">
                        {formatMoney(je.total_debit, je.currency)}
                      </td>
                      <td className="px-4 py-3 text-right font-medium tabular-nums">
                        {formatMoney(je.total_credit, je.currency)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              total={total}
              limit={PAGE_LIMIT}
              offset={offset}
              visibleCount={items.length}
              itemLabel="journals"
              onOffsetChange={setOffset}
            />
          </Card>
        )}

        <Modal
          open={createOpen}
          onClose={() => setCreateOpen(false)}
          title="New Draft Journal Entry"
          className="max-h-[90vh] max-w-4xl overflow-y-auto"
        >
          <form onSubmit={(e) => void handleCreateSubmit(e)} className="space-y-4">
            <FinanceFeedback error={errorObj} fallback="Unable to create draft journal." />
            <div className="grid gap-4 sm:grid-cols-3">
              <div className="space-y-1.5">
                <Label htmlFor="je-posting-date">Posting Date</Label>
                <DateInput
                  id="je-posting-date"
                  value={postingDate}
                  onChange={(e) => setPostingDate(e.target.value)}
                  required
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="je-kind">Entry Type</Label>
                <Select
                  id="je-kind"
                  value={entryKind}
                  onChange={(e) => setEntryKind(e.target.value as JournalEntryKind)}
                  className="min-h-[44px] sm:min-h-0"
                >
                  <option value="manual">Manual Journal</option>
                  <option value="opening_balance">Opening Balance</option>
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="je-ref">Reference (optional)</Label>
                <Input
                  id="je-ref"
                  value={reference}
                  onChange={(e) => setReference(e.target.value)}
                  maxLength={100}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="je-desc">Description</Label>
              <Input
                id="je-desc"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                required
                maxLength={500}
                placeholder="e.g. Monthly office rent accrual"
                className="min-h-[44px] sm:min-h-0"
              />
            </div>

            <JournalLinesEditor
              lines={lines}
              leafAccounts={leafAccounts}
              currency={functionalCurrency}
              onChange={setLines}
            />

            <div className="flex justify-end gap-2 pt-2">
              <Button
                type="button"
                variant="outline"
                className="min-h-[44px] sm:min-h-0"
                onClick={() => setCreateOpen(false)}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                className="min-h-[44px] sm:min-h-0"
                disabled={createMutation.isPending}
              >
                {createMutation.isPending ? "Saving..." : "Save Draft"}
              </Button>
            </div>
          </form>
        </Modal>
      </div>
    </FinanceRouteGuard>
  );
}
