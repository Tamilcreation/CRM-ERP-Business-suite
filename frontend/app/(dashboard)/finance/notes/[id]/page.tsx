"use client";

import { AlertTriangle, Ban, CheckCircle2, Lock, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import {
  AR_PERMS,
  ArFeedback,
  ArStatusBadge,
  SupplyTypeBadge,
} from "@/components/finance/ar-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useArNote,
  useDeleteArNote,
  useIssueArNote,
  useVoidArNote,
} from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import { toast } from "@/stores/toast-store";

export default function ArNoteDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const noteId = params?.id ?? "";

  const { hasPermission } = useAuth();
  const canUpdate = hasPermission(AR_PERMS.NOTES_UPDATE);
  const canIssue = hasPermission(AR_PERMS.NOTES_ISSUE);
  const canVoid = hasPermission(AR_PERMS.NOTES_VOID);

  const noteQuery = useArNote(noteId);
  const issueMutation = useIssueArNote();
  const voidMutation = useVoidArNote();
  const deleteMutation = useDeleteArNote();
  const issueIntent = useIdempotencyIntent();
  const voidIntent = useIdempotencyIntent();

  const [issueOpen, setIssueOpen] = useState(false);
  const [issueOverride, setIssueOverride] = useState("");
  const [voidOpen, setVoidOpen] = useState(false);
  const [voidDate, setVoidDate] = useState("");
  const [voidReason, setVoidReason] = useState("");
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);

  const note = noteQuery.data;
  const isDraft = note?.status === "draft";
  const isIssued = note?.status === "issued";

  async function handleIssue() {
    if (!note) return;
    setActionError(null);
    try {
      const issued = await issueIntent.runOnce(async (key) =>
        issueMutation.mutateAsync({
          noteId: note.id,
          payload: {
            expected_version: note.version,
            closed_period_override_reason: issueOverride.trim() || null,
          },
          idempotencyKey: key,
        })
      );
      setIssueOpen(false);
      if (issued) {
        toast({
          title: `Issued ${issued.note_number ?? "note"}.`,
          variant: "success",
        });
      }
    } catch (err) {
      setActionError(err);
      setIssueOpen(false);
    }
  }

  async function handleVoid(e: FormEvent) {
    e.preventDefault();
    if (!note) return;
    setActionError(null);
    try {
      const voided = await voidIntent.runOnce(async (key) =>
        voidMutation.mutateAsync({
          noteId: note.id,
          payload: {
            expected_version: note.version,
            void_date: voidDate,
            reason: voidReason.trim(),
          },
          idempotencyKey: key,
        })
      );
      setVoidOpen(false);
      if (voided) {
        toast({
          title: `Voided ${voided.note_number ?? "note"}.`,
          variant: "success",
        });
      }
    } catch (err) {
      setActionError(err);
      setVoidOpen(false);
    }
  }

  async function handleDelete() {
    if (!note) return;
    setActionError(null);
    try {
      await deleteMutation.mutateAsync({
        noteId: note.id,
        expectedVersion: note.version,
      });
      toast({ title: "Note draft deleted.", variant: "success" });
      router.push("/finance/notes");
    } catch (err) {
      setActionError(err);
      setDeleteOpen(false);
    }
  }

  return (
    <FinanceRouteGuard
      permission={AR_PERMS.NOTES_READ}
      title="AR Note Detail"
    >
      <div className="space-y-6">
        <Breadcrumbs
          items={[
            { label: "Finance", href: "/finance" },
            { label: "Credit & Debit Notes", href: "/finance/notes" },
            { label: note?.note_number ?? "Draft" },
          ]}
        />

        {noteQuery.isLoading ? (
          <Skeleton className="h-64 w-full" />
        ) : noteQuery.isError || !note ? (
          <ErrorState
            message="Could not load credit/debit note."
            onRetry={() => void noteQuery.refetch()}
          />
        ) : (
          <>
            <PageHeader
              title={note.note_number ?? `Draft ${note.note_type === "credit_note" ? "Credit" : "Debit"} Note`}
              description={`Against ${note.original_invoice_number_snapshot} · Date: ${note.note_date} · v${note.version}`}
              actions={
                <div className="flex flex-wrap gap-2">
                  <Badge variant={note.note_type === "credit_note" ? "warning" : "teal"}>
                    {note.note_type === "credit_note" ? "Credit Note" : "Debit Note"}
                  </Badge>
                  <ArStatusBadge status={note.status} />
                  <SupplyTypeBadge supplyType={note.supply_type} />
                  {isDraft && canIssue ? (
                    <Button
                      type="button"
                      className="min-h-[44px] sm:min-h-0"
                      onClick={() => setIssueOpen(true)}
                    >
                      <CheckCircle2 className="mr-1.5 h-4 w-4" />
                      Issue Note
                    </Button>
                  ) : null}
                  {isDraft && canUpdate ? (
                    <Button
                      type="button"
                      variant="danger"
                      className="min-h-[44px] sm:min-h-0"
                      onClick={() => setDeleteOpen(true)}
                    >
                      <Trash2 className="mr-1.5 h-4 w-4" />
                      Delete Draft
                    </Button>
                  ) : null}
                  {isIssued && canVoid ? (
                    <Button
                      type="button"
                      variant="danger"
                      className="min-h-[44px] sm:min-h-0"
                      onClick={() => {
                        setVoidDate(note.note_date);
                        setVoidOpen(true);
                      }}
                    >
                      <Ban className="mr-1.5 h-4 w-4" />
                      Void
                    </Button>
                  ) : null}
                </div>
              }
            />

            {note.sec_34_time_limit_exceeded ? (
              <div
                role="note"
                className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-subtle px-4 py-3 text-sm text-warning-subtle-foreground"
              >
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>
                  <strong>Sec 34 Warning:</strong> Issued after the statutory
                  November 30 deadline for original invoice{" "}
                  {note.original_invoice_number_snapshot}.
                </span>
              </div>
            ) : null}

            {!isDraft ? (
              <div
                role="status"
                className="flex items-start gap-2.5 rounded-lg border border-border bg-surface-subtle px-4 py-3 text-sm"
              >
                <Lock className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
                <span>
                  <strong>Immutable {note.status} note:</strong> Line items and
                  inherited tax/PoS snapshots are permanently locked.
                </span>
              </div>
            ) : null}

            <ArFeedback
              error={actionError}
              fallback="Note operation failed."
              onReload={() => {
                setActionError(null);
                void noteQuery.refetch();
              }}
            />

            <div className="grid gap-4 lg:grid-cols-2">
              <Card>
                <CardHeader>
                  <CardTitle>Reference &amp; Reason</CardTitle>
                </CardHeader>
                <CardContent className="space-y-2 text-sm">
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Original Invoice</span>
                    <Link
                      className="font-mono font-medium text-primary underline"
                      href={`/finance/invoices/${note.original_invoice_id}`}
                    >
                      {note.original_invoice_number_snapshot}
                    </Link>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Reason Code</span>
                    <span>{note.reason_code.replace(/_/g, " ")}</span>
                  </div>
                  <div>
                    <span className="text-xs text-muted-foreground">Explanation</span>
                    <p>{note.reason_text}</p>
                  </div>
                  {note.journal_entry_id ? (
                    <Link
                      className="inline-block text-sm font-medium text-primary underline"
                      href={`/finance/journals/${note.journal_entry_id}`}
                    >
                      View GL Journal Entry
                    </Link>
                  ) : null}
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>Totals</CardTitle>
                </CardHeader>
                <CardContent className="space-y-1.5 text-sm">
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Taxable subtotal</span>
                    <span className="font-mono tabular-nums">
                      {note.currency} {note.taxable_subtotal}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">CGST / SGST / IGST</span>
                    <span className="font-mono tabular-nums">
                      {note.cgst_total} / {note.sgst_total} / {note.igst_total}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Round-off</span>
                    <span className="font-mono tabular-nums">
                      {note.currency} {note.round_off_amount}
                    </span>
                  </div>
                  <div className="flex justify-between border-t border-border pt-2 font-semibold">
                    <span>Grand Total</span>
                    <span className="font-mono tabular-nums">
                      {note.currency} {note.grand_total}
                    </span>
                  </div>
                </CardContent>
              </Card>
            </div>

            <Card>
              <CardHeader>
                <CardTitle>Note Lines</CardTitle>
              </CardHeader>
              <CardContent className="overflow-x-auto">
                <table className="w-full min-w-[680px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-border text-xs uppercase tracking-wide text-muted-foreground">
                      <th className="py-2 pr-3">#</th>
                      <th className="py-2 pr-3">Description</th>
                      <th className="py-2 pr-3 text-right">Qty</th>
                      <th className="py-2 pr-3 text-right">Price</th>
                      <th className="py-2 pr-3 text-right">Taxable</th>
                      <th className="py-2 pr-3 text-right">Tax</th>
                      <th className="py-2 text-right">Total</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {note.lines.map((ln) => (
                      <tr key={ln.id}>
                        <td className="py-2.5 pr-3 font-mono text-xs">{ln.line_number}</td>
                        <td className="py-2.5 pr-3">{ln.description}</td>
                        <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                          {ln.quantity}
                        </td>
                        <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                          {ln.unit_price}
                        </td>
                        <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                          {ln.taxable_amount}
                        </td>
                        <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                          {ln.tax_amount}
                        </td>
                        <td className="py-2.5 text-right font-mono font-medium tabular-nums">
                          {ln.line_total}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </CardContent>
            </Card>

            <Modal
              open={issueOpen}
              onClose={() => setIssueOpen(false)}
              title="Issue AR Note"
              description="Posts to GL and allocates a gapless FY note number atomically."
            >
              <div className="space-y-4">
                <div className="space-y-1.5">
                  <Label htmlFor="noteIssueOverride">
                    Closed-period override reason (optional)
                  </Label>
                  <Input
                    id="noteIssueOverride"
                    value={issueOverride}
                    onChange={(e) => setIssueOverride(e.target.value)}
                  />
                </div>
                <div className="flex justify-end gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    className="min-h-[44px] sm:min-h-0"
                    onClick={() => setIssueOpen(false)}
                  >
                    Cancel
                  </Button>
                  <Button
                    type="button"
                    className="min-h-[44px] sm:min-h-0"
                    disabled={issueMutation.isPending}
                    onClick={() => void handleIssue()}
                  >
                    Confirm &amp; Issue
                  </Button>
                </div>
              </div>
            </Modal>

            <Modal
              open={voidOpen}
              onClose={() => setVoidOpen(false)}
              title={`Void ${note.note_number ?? "Note"}`}
              description="Allowed only within the note's original fiscal period."
            >
              <form onSubmit={(e) => void handleVoid(e)} className="space-y-4">
                <div className="space-y-1.5">
                  <Label htmlFor="noteVoidDate">Void Date *</Label>
                  <Input
                    id="noteVoidDate"
                    type="date"
                    required
                    value={voidDate}
                    onChange={(e) => setVoidDate(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="noteVoidReason">Reason *</Label>
                  <Input
                    id="noteVoidReason"
                    required
                    value={voidReason}
                    onChange={(e) => setVoidReason(e.target.value)}
                  />
                </div>
                <div className="flex justify-end gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    className="min-h-[44px] sm:min-h-0"
                    onClick={() => setVoidOpen(false)}
                  >
                    Cancel
                  </Button>
                  <Button
                    type="submit"
                    variant="danger"
                    className="min-h-[44px] sm:min-h-0"
                    disabled={voidMutation.isPending}
                  >
                    Void Note
                  </Button>
                </div>
              </form>
            </Modal>

            <ConfirmDialog
              open={deleteOpen}
              onClose={() => setDeleteOpen(false)}
              onConfirm={() => void handleDelete()}
              title="Delete note draft?"
              description="Draft notes have no assigned serial number and can be safely deleted."
              confirmLabel="Delete Draft"
              variant="danger"
              loading={deleteMutation.isPending}
            />
          </>
        )}
      </div>
    </FinanceRouteGuard>
  );
}
