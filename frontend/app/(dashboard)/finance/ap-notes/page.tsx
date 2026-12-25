"use client";

import { Download, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import {
  AP_PERMS,
  ApCaReviewNotice,
  ApFeedback,
  ApNoteDirectionBadge,
} from "@/components/finance/ap-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Pagination } from "@/components/ui/pagination";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useApNotes } from "@/hooks/use-ap";
import { useAuth } from "@/hooks/use-auth";
import { exportApNotesCsv } from "@/services/ap";
import { toast } from "@/stores/toast-store";
import type { ApNoteStatus, ApNoteType } from "@/types/ap";

const PAGE_SIZE = 25;

export default function ApNotesPage() {
  return (
    <FinanceRouteGuard
      permission={AP_PERMS.NOTES_READ}
      title="AP Debit & Credit Notes"
    >
      <ApNotesContent />
    </FinanceRouteGuard>
  );
}

function ApNotesContent() {
  const { hasPermission } = useAuth();
  const canCreate = hasPermission(AP_PERMS.NOTES_CREATE);
  const canExport = hasPermission(AP_PERMS.NOTES_EXPORT);

  const [q, setQ] = useState("");
  const [noteType, setNoteType] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);

  const notesQuery = useApNotes({
    q: q.trim() || undefined,
    note_type: (noteType as ApNoteType) || undefined,
    status: (statusFilter as ApNoteStatus) || undefined,
    limit: PAGE_SIZE,
    offset,
  });

  async function handleExportCsv() {
    setActionError(null);
    setExporting(true);
    try {
      const csvText = await exportApNotesCsv({
        q: q.trim() || undefined,
        note_type: (noteType as ApNoteType) || undefined,
        status: (statusFilter as ApNoteStatus) || undefined,
      });
      const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "ap-notes.csv";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast({ title: "Exported AP notes CSV.", variant: "success" });
    } catch (err) {
      setActionError(err);
    } finally {
      setExporting(false);
    }
  }

  const rows = notesQuery.data?.items ?? [];
  const total = notesQuery.data?.total ?? 0;

  return (
    <div className="min-w-0 space-y-6">
      <Breadcrumbs
        items={[
          { label: "Finance", href: "/finance" },
          { label: "AP Debit & Credit Notes" },
        ]}
      />

      <PageHeader
        title="AP Debit & Credit Notes"
        description="Buyer perspective: AP Debit Notes (DNAP-) reduce supplier liability (Dr 2100 AP); AP Credit Notes (CNAP-) increase supplier liability (Cr 2100 AP)."
        actions={
          <div className="flex flex-wrap gap-2">
            {canExport ? (
              <Button
                type="button"
                variant="outline"
                className="min-h-[44px] sm:min-h-0"
                disabled={exporting}
                onClick={() => void handleExportCsv()}
              >
                <Download className="mr-1.5 h-4 w-4" aria-hidden="true" />
                {exporting ? "Exporting..." : "Export CSV"}
              </Button>
            ) : null}
            {canCreate ? (
              <Button asChild className="min-h-[44px] sm:min-h-0">
                <Link href="/finance/ap-notes/new">
                  <Plus className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  New AP Note
                </Link>
              </Button>
            ) : null}
          </div>
        }
      />

      <ApCaReviewNotice />
      <ApFeedback error={actionError} fallback="Export failed." />

      <Card>
        <CardContent className="grid gap-3 pt-5 sm:grid-cols-2 lg:grid-cols-4">
          <div className="relative sm:col-span-2">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
              aria-hidden="true"
            />
            <Input
              aria-label="Search AP notes"
              placeholder="Search note # or supplier note #..."
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                setOffset(0);
              }}
              className="min-h-[44px] pl-9 sm:min-h-0"
            />
          </div>

          <Select
            aria-label="Filter by note type"
            value={noteType}
            onChange={(e) => {
              setNoteType(e.target.value);
              setOffset(0);
            }}
            className="min-h-[44px] sm:min-h-0"
          >
            <option value="">All note types</option>
            <option value="debit_note">Debit Note (↓ AP)</option>
            <option value="credit_note">Credit Note (↑ AP)</option>
          </Select>

          <Select
            aria-label="Filter by note status"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setOffset(0);
            }}
            className="min-h-[44px] sm:min-h-0"
          >
            <option value="">All statuses</option>
            <option value="draft">Draft</option>
            <option value="posted">Posted</option>
            <option value="void">Void</option>
          </Select>
        </CardContent>
      </Card>

      {notesQuery.isLoading ? (
        <Skeleton className="h-64 w-full" />
      ) : notesQuery.isError ? (
        <ErrorState
          message="Could not load AP notes."
          onRetry={() => void notesQuery.refetch()}
        />
      ) : rows.length === 0 ? (
        <EmptyState
          title="No AP notes found"
          description="Adjust your filters or create a debit/credit note against a posted supplier bill."
          action={
            canCreate ? (
              <Button asChild className="min-h-[44px] sm:min-h-0">
                <Link href="/finance/ap-notes/new">New AP Note</Link>
              </Button>
            ) : undefined
          }
        />
      ) : (
        <Card>
          <CardContent className="pt-4">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] text-left text-sm">
                <thead>
                  <tr className="border-b border-border text-xs text-muted-foreground">
                    <th className="py-2 pr-3">Note #</th>
                    <th className="py-2 pr-3">Direction</th>
                    <th className="py-2 pr-3">Supplier Note #</th>
                    <th className="py-2 pr-3">Reason</th>
                    <th className="py-2 pr-3">Posting Date</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2 text-right">Grand Total</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((note) => (
                    <tr
                      key={note.id}
                      className="border-b border-border/50 last:border-0 hover:bg-surface-subtle/60"
                    >
                      <td className="py-3 pr-3 font-mono text-xs">
                        <Link
                          href={`/finance/ap-notes/${note.id}`}
                          className="font-medium text-primary hover:underline"
                        >
                          {note.note_number ?? "DRAFT"}
                        </Link>
                      </td>
                      <td className="py-3 pr-3">
                        <ApNoteDirectionBadge noteType={note.note_type} />
                      </td>
                      <td className="py-3 pr-3 font-mono text-xs">
                        {note.supplier_note_number}
                        <span className="block text-[11px] text-muted-foreground">
                          FY {note.supplier_note_fy_code}
                        </span>
                      </td>
                      <td className="py-3 pr-3 text-xs">
                        {note.reason_code}
                        {note.restores_qty ? (
                          <Badge variant="outline" className="ml-1.5">
                            Qty settlement
                          </Badge>
                        ) : (
                          <Badge variant="secondary" className="ml-1.5">
                            Price/Tax only
                          </Badge>
                        )}
                      </td>
                      <td className="py-3 pr-3 font-mono text-xs tabular-nums">
                        {note.posting_date}
                      </td>
                      <td className="py-3 pr-3">
                        <Badge
                          variant={
                            note.status === "posted"
                              ? "success"
                              : note.status === "void"
                                ? "danger"
                                : "secondary"
                          }
                        >
                          {note.status}
                        </Badge>
                      </td>
                      <td className="py-3 text-right font-mono text-xs font-medium tabular-nums">
                        {note.currency} {note.grand_total}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="mt-4">
              <Pagination
                total={total}
                offset={offset}
                limit={PAGE_SIZE}
                visibleCount={rows.length}
                itemLabel="AP notes"
                onOffsetChange={setOffset}
              />
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
