"use client";

import { AlertTriangle, Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { AR_PERMS, ArStatusBadge } from "@/components/finance/ar-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Pagination } from "@/components/ui/pagination";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useArNotes } from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import type { InvoiceStatus, NoteType } from "@/types/ar";

const PAGE_SIZE = 25;

export default function ArNotesPage() {
  const { hasPermission } = useAuth();
  const canCreate = hasPermission(AR_PERMS.NOTES_CREATE);
  const [noteType, setNoteType] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [offset, setOffset] = useState(0);

  const notesQuery = useArNotes({
    note_type: (noteType as NoteType) || undefined,
    status: (statusFilter as InvoiceStatus) || undefined,
    limit: PAGE_SIZE,
    offset,
  });

  const rows = notesQuery.data?.items ?? [];
  const total = notesQuery.data?.total ?? 0;

  return (
    <FinanceRouteGuard
      permission={AR_PERMS.NOTES_READ}
      title="Credit & Debit Notes"
    >
      <div className="space-y-6">
        <Breadcrumbs
          items={[
            { label: "Finance", href: "/finance" },
            { label: "Credit & Debit Notes" },
          ]}
        />

        <PageHeader
          title="AR Credit & Debit Notes"
          description="Notes linked to original issued invoice lines with inherited tax/PoS snapshots, row-locked caps (A15), and CGST Sec 34 Nov 30 warnings."
          actions={
            canCreate ? (
              <Button asChild className="min-h-[44px] sm:min-h-0">
                <Link href="/finance/notes/new">
                  <Plus className="mr-1.5 h-4 w-4" />
                  New note
                </Link>
              </Button>
            ) : undefined
          }
        />

        <Card>
          <CardContent className="space-y-4 p-4 sm:p-6">
            <div className="grid gap-3 sm:grid-cols-2 lg:w-1/2">
              <Select
                aria-label="Filter by note type"
                value={noteType}
                onChange={(e) => {
                  setNoteType(e.target.value);
                  setOffset(0);
                }}
              >
                <option value="">All note types</option>
                <option value="credit_note">Credit Notes</option>
                <option value="debit_note">Debit Notes</option>
              </Select>
              <Select
                aria-label="Filter by note status"
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setOffset(0);
                }}
              >
                <option value="">All statuses</option>
                <option value="draft">Draft</option>
                <option value="issued">Issued</option>
                <option value="void">Void</option>
              </Select>
            </div>

            {notesQuery.isLoading ? (
              <div className="space-y-2">
                <Skeleton className="h-10 w-full" />
                <Skeleton className="h-10 w-full" />
              </div>
            ) : notesQuery.isError ? (
              <ErrorState
                message="Could not load credit and debit notes."
                onRetry={() => void notesQuery.refetch()}
              />
            ) : rows.length === 0 ? (
              <EmptyState
                title="No credit or debit notes"
                description="Create a credit or debit note against an issued AR invoice."
                action={
                  canCreate ? (
                    <Button asChild>
                      <Link href="/finance/notes/new">
                        <Plus className="mr-1.5 h-4 w-4" />
                        Create note draft
                      </Link>
                    </Button>
                  ) : undefined
                }
              />
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[780px] text-left text-sm">
                    <thead>
                      <tr className="border-b border-border text-xs uppercase tracking-wide text-muted-foreground">
                        <th className="py-2.5 pr-4">Number</th>
                        <th className="py-2.5 pr-4">Type</th>
                        <th className="py-2.5 pr-4">Original Invoice</th>
                        <th className="py-2.5 pr-4">Date</th>
                        <th className="py-2.5 pr-4">Status</th>
                        <th className="py-2.5 pr-4 text-right">Grand Total</th>
                        <th className="py-2.5 text-right">Action</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {rows.map((note) => (
                        <tr key={note.id} className="hover:bg-surface-hover">
                          <td className="py-3 pr-4 font-mono font-medium">
                            {note.note_number ?? "DRAFT"}
                          </td>
                          <td className="py-3 pr-4">
                            <Badge variant={note.note_type === "credit_note" ? "warning" : "teal"}>
                              {note.note_type === "credit_note" ? "Credit Note" : "Debit Note"}
                            </Badge>
                          </td>
                          <td className="py-3 pr-4 font-mono text-xs">
                            {note.original_invoice_number_snapshot}
                          </td>
                          <td className="py-3 pr-4 font-mono text-xs text-muted-foreground">
                            {note.note_date}
                            {note.sec_34_time_limit_exceeded ? (
                              <span className="ml-2 inline-flex items-center gap-1 text-warning">
                                <AlertTriangle className="h-3.5 w-3.5" />
                                Sec 34
                              </span>
                            ) : null}
                          </td>
                          <td className="py-3 pr-4">
                            <ArStatusBadge status={note.status} />
                          </td>
                          <td className="py-3 pr-4 text-right font-mono font-medium tabular-nums">
                            {note.currency} {note.grand_total}
                          </td>
                          <td className="py-3 text-right">
                            <Button
                              asChild
                              size="sm"
                              variant="outline"
                              className="min-h-[44px] sm:min-h-0"
                            >
                              <Link href={`/finance/notes/${note.id}`}>View</Link>
                            </Button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <Pagination
                  total={total}
                  limit={PAGE_SIZE}
                  offset={offset}
                  visibleCount={rows.length}
                  itemLabel="notes"
                  onOffsetChange={setOffset}
                />
              </>
            )}
          </CardContent>
        </Card>
      </div>
    </FinanceRouteGuard>
  );
}
