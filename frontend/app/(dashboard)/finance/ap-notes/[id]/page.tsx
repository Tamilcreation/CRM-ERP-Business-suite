"use client";

import {
  ArrowLeft,
  Ban,
  CheckCircle2,
  ExternalLink,
  Lock,
  Save,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import {
  AP_NOTE_REASON_OPTIONS,
  AP_PERMS,
  ApCaReviewNotice,
  ApFeedback,
  ApNoteDirectionBadge,
  isApVersionConflictError,
} from "@/components/finance/ap-helpers";
import { FINANCE_PERMS } from "@/components/finance/finance-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useApNote,
  useDeleteApNote,
  usePostApNote,
  useUpdateApNote,
  useVoidApNote,
} from "@/hooks/use-ap";
import { useAuth } from "@/hooks/use-auth";
import { toast } from "@/stores/toast-store";
import type { ApNoteDetailRead, ApNoteReasonCode } from "@/types/ap";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export default function ApNoteDetailPage() {
  return (
    <FinanceRouteGuard permission={AP_PERMS.NOTES_READ} title="AP Note Detail">
      <ApNoteDetailContent />
    </FinanceRouteGuard>
  );
}

function ApNoteDetailContent() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const noteId = typeof params?.id === "string" ? params.id : "";

  const { hasPermission } = useAuth();
  const canUpdate = hasPermission(AP_PERMS.NOTES_UPDATE);
  const canPost = hasPermission(AP_PERMS.NOTES_POST);
  const canVoid = hasPermission(AP_PERMS.NOTES_VOID);
  const canReadJournals = hasPermission(FINANCE_PERMS.JOURNALS_READ);
  const canReadBills = hasPermission(AP_PERMS.BILLS_READ);

  const noteQuery = useApNote(noteId);
  const note = noteQuery.data;
  const isDraft = note?.status === "draft";
  const isPosted = note?.status === "posted";
  const isVoid = note?.status === "void";

  const updateMutation = useUpdateApNote();
  const deleteMutation = useDeleteApNote();
  const postMutation = usePostApNote();
  const voidMutation = useVoidApNote();
  const postKey = useIdempotencyIntent();
  const voidKey = useIdempotencyIntent();

  const [loadedVersion, setLoadedVersion] = useState<number | null>(null);
  const [editSupNo, setEditSupNo] = useState("");
  const [editSupDate, setEditSupDate] = useState("");
  const [editPostingDate, setEditPostingDate] = useState("");
  const [editReasonCode, setEditReasonCode] = useState<ApNoteReasonCode>("price_correction");
  const [editReasonText, setEditReasonText] = useState("");
  const [editNotes, setEditNotes] = useState("");

  const [actionError, setActionError] = useState<unknown>(null);
  const [postOpen, setPostOpen] = useState(false);
  const [postConfirm, setPostConfirm] = useState("");
  const [postOverride, setPostOverride] = useState("");
  const [voidOpen, setVoidOpen] = useState(false);
  const [voidConfirm, setVoidConfirm] = useState("");
  const [voidDate, setVoidDate] = useState(todayIso());
  const [voidReason, setVoidReason] = useState("");
  const [voidOverride, setVoidOverride] = useState("");
  const [deleteOpen, setDeleteOpen] = useState(false);

  function hydrate(n: ApNoteDetailRead) {
    setEditSupNo(n.supplier_note_number);
    setEditSupDate(n.supplier_note_date);
    setEditPostingDate(n.posting_date);
    setEditReasonCode((n.reason_code as ApNoteReasonCode) || "other");
    setEditReasonText(n.reason_text ?? "");
    setEditNotes(n.notes ?? "");
    setLoadedVersion(n.version);
  }

  useEffect(() => {
    if (note && loadedVersion === null) {
      hydrate(note);
    }
  }, [note, loadedVersion]);

  async function handleReloadLatest() {
    setActionError(null);
    const refreshed = await noteQuery.refetch();
    if (refreshed.data) {
      hydrate(refreshed.data);
      toast({ title: "Reloaded latest AP note.", variant: "success" });
    }
  }

  async function handleSaveDraft(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!note) return;
    setActionError(null);
    try {
      const updated = await updateMutation.mutateAsync({
        noteId: note.id,
        payload: {
          expected_version: note.version,
          supplier_note_number: editSupNo.trim(),
          supplier_note_date: editSupDate,
          posting_date: editPostingDate,
          reason_code: editReasonCode,
          reason_text: editReasonText.trim() || null,
          notes: editNotes.trim() || null,
        },
      });
      hydrate(updated);
      toast({ title: "Draft AP note updated.", variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleDelete() {
    if (!note) return;
    setActionError(null);
    try {
      await deleteMutation.mutateAsync({ noteId: note.id, expectedVersion: note.version });
      toast({ title: "Draft AP note deleted.", variant: "success" });
      router.push("/finance/ap-notes");
    } catch (err) {
      setDeleteOpen(false);
      setActionError(err);
    }
  }

  async function handlePost(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!note || postConfirm.trim().toUpperCase() !== "POST") return;
    setActionError(null);
    try {
      const posted = await postKey.runOnce((key) =>
        postMutation.mutateAsync({
          noteId: note.id,
          payload: {
            expected_version: note.version,
            closed_period_override_reason: postOverride.trim() || null,
          },
          idempotencyKey: key,
        })
      );
      if (posted) {
        hydrate(posted);
        setPostOpen(false);
        setPostConfirm("");
        setPostOverride("");
        toast({ title: `Posted ${posted.note_number ?? "AP note"}.`, variant: "success" });
      }
    } catch (err) {
      setActionError(err);
      if (!isApVersionConflictError(err)) {
        setPostOpen(false);
      }
    }
  }

  async function handleVoid(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!note || voidConfirm.trim().toUpperCase() !== "VOID") return;
    setActionError(null);
    try {
      const voided = await voidKey.runOnce((key) =>
        voidMutation.mutateAsync({
          noteId: note.id,
          payload: {
            expected_version: note.version,
            void_date: voidDate,
            reason: voidReason.trim(),
            closed_period_override_reason: voidOverride.trim() || null,
          },
          idempotencyKey: key,
        })
      );
      if (voided) {
        hydrate(voided);
        setVoidOpen(false);
        setVoidConfirm("");
        setVoidReason("");
        setVoidOverride("");
        toast({ title: `Voided ${voided.note_number ?? "AP note"}.`, variant: "success" });
      }
    } catch (err) {
      setActionError(err);
      if (!isApVersionConflictError(err)) {
        setVoidOpen(false);
      }
    }
  }

  if (noteQuery.isLoading) {
    return <Skeleton className="h-96 w-full" />;
  }
  if (noteQuery.isError || !note) {
    return (
      <ErrorState
        title="AP note not found"
        message="This AP note could not be loaded."
        onRetry={() => void noteQuery.refetch()}
      />
    );
  }

  const busy =
    updateMutation.isPending ||
    deleteMutation.isPending ||
    postMutation.isPending ||
    voidMutation.isPending;

  return (
    <div className="min-w-0 space-y-6">
      <Breadcrumbs
        items={[
          { label: "Finance", href: "/finance" },
          { label: "AP Debit & Credit Notes", href: "/finance/ap-notes" },
          { label: note.note_number ?? note.supplier_note_number },
        ]}
      />

      <PageHeader
        title={note.note_number ?? `Draft — ${note.supplier_note_number}`}
        description={`${
          note.note_type === "debit_note"
            ? "Buyer Debit Note — reduces supplier AP (Dr 2100)"
            : "Buyer Credit Note — increases supplier AP (Cr 2100)"
        } · ${note.supplier_note_fy_code} · v${note.version}`}
        actions={
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="outline" asChild className="min-h-[44px] sm:min-h-0">
              <Link href="/finance/ap-notes">
                <ArrowLeft className="mr-1.5 h-4 w-4" aria-hidden="true" />
                Back
              </Link>
            </Button>
            {isDraft && canPost ? (
              <Button
                type="button"
                disabled={busy}
                className="min-h-[44px] sm:min-h-0"
                onClick={() => {
                  postKey.resetKey();
                  setPostConfirm("");
                  setActionError(null);
                  setPostOpen(true);
                }}
              >
                <CheckCircle2 className="mr-1.5 h-4 w-4" aria-hidden="true" />
                Post Note
              </Button>
            ) : null}
            {isDraft && canUpdate ? (
              <Button
                type="button"
                variant="danger"
                disabled={busy}
                className="min-h-[44px] sm:min-h-0"
                onClick={() => setDeleteOpen(true)}
              >
                <Trash2 className="mr-1.5 h-4 w-4" aria-hidden="true" />
                Delete Draft
              </Button>
            ) : null}
            {isPosted && canVoid ? (
              <Button
                type="button"
                variant="danger"
                disabled={busy}
                className="min-h-[44px] sm:min-h-0"
                onClick={() => {
                  voidKey.resetKey();
                  setVoidConfirm("");
                  setVoidDate(todayIso());
                  setActionError(null);
                  setVoidOpen(true);
                }}
              >
                <Ban className="mr-1.5 h-4 w-4" aria-hidden="true" />
                Void Note
              </Button>
            ) : null}
          </div>
        }
      />

      <ApCaReviewNotice />
      <ApFeedback
        error={actionError}
        fallback="Action failed."
        onReload={() => void handleReloadLatest()}
      />

      {isPosted || isVoid ? (
        <div
          role="note"
          className="flex items-start gap-2.5 rounded-lg border border-border bg-surface-subtle px-4 py-3 text-xs text-muted-foreground"
        >
          <Lock className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <p>
            <strong>Immutable {note.status} document:</strong> Posted and void AP notes cannot be
            edited or deleted.{isVoid && note.void_reason ? ` Void reason: ${note.void_reason}` : ""}
          </p>
        </div>
      ) : null}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Direction & Status</CardDescription>
            <CardTitle className="flex flex-wrap gap-1.5">
              <ApNoteDirectionBadge noteType={note.note_type} />
              <Badge
                variant={
                  isPosted ? "success" : isVoid ? "danger" : "secondary"
                }
              >
                {note.status}
              </Badge>
            </CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Grand Total</CardDescription>
            <CardTitle className="font-mono text-lg tabular-nums">
              {note.currency} {note.grand_total}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-[11px] text-muted-foreground">
            {note.lines.some((ln) => ln.is_quantity_settlement)
              ? "RTS quantity settlement (clears billed RTS; stock already reversed on GRN return)"
              : note.restores_qty
                ? "Quantity settlement (clears billed RTS)"
                : "Price/tax adjustment only (never restores stock)"}
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Original Bill</CardDescription>
            <CardTitle className="text-xs">
              {canReadBills ? (
                <Link
                  href={`/finance/bills/${note.original_bill_id}`}
                  className="inline-flex items-center gap-1 font-mono text-primary hover:underline"
                >
                  View Bill <ExternalLink className="h-3 w-3" />
                </Link>
              ) : (
                <span className="font-mono">{note.original_bill_id.slice(0, 8)}</span>
              )}
            </CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Linked GL Journals</CardDescription>
            <CardTitle className="space-y-1 text-xs">
              {note.journal_entry_id ? (
                canReadJournals ? (
                  <Link
                    href={`/finance/journals/${note.journal_entry_id}`}
                    className="inline-flex items-center gap-1 font-mono text-primary hover:underline"
                  >
                    Posting JE <ExternalLink className="h-3 w-3" />
                  </Link>
                ) : (
                  <span className="font-mono">{note.journal_entry_id.slice(0, 8)}</span>
                )
              ) : (
                <span className="text-muted-foreground">Not posted yet</span>
              )}
              {note.reversal_journal_entry_id && canReadJournals ? (
                <Link
                  href={`/finance/journals/${note.reversal_journal_entry_id}`}
                  className="block font-mono text-danger hover:underline"
                >
                  Reversal JE
                </Link>
              ) : null}
            </CardTitle>
          </CardHeader>
        </Card>
      </div>

      {isDraft && canUpdate ? (
        <Card>
          <CardHeader>
            <CardTitle>Edit Draft Header</CardTitle>
            <CardDescription>Uses expected_version={note.version}.</CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={(e) => void handleSaveDraft(e)} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              <div className="space-y-1.5">
                <Label htmlFor="en-no">Supplier Note #</Label>
                <Input
                  id="en-no"
                  required
                  value={editSupNo}
                  onChange={(e) => setEditSupNo(e.target.value)}
                  className="min-h-[44px] font-mono sm:min-h-0"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="en-sdate">Supplier Note Date</Label>
                <Input
                  id="en-sdate"
                  type="date"
                  required
                  value={editSupDate}
                  onChange={(e) => setEditSupDate(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="en-pdate">GL Posting Date</Label>
                <Input
                  id="en-pdate"
                  type="date"
                  required
                  value={editPostingDate}
                  onChange={(e) => setEditPostingDate(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="en-rcode">Reason Code</Label>
                <Select
                  id="en-rcode"
                  value={editReasonCode}
                  onChange={(e) => setEditReasonCode(e.target.value as ApNoteReasonCode)}
                  className="min-h-[44px] sm:min-h-0"
                >
                  {AP_NOTE_REASON_OPTIONS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </Select>
              </div>
              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="en-rtext">Reason Text</Label>
                <Input
                  id="en-rtext"
                  value={editReasonText}
                  onChange={(e) => setEditReasonText(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <div className="space-y-1.5 sm:col-span-3">
                <Label htmlFor="en-notes">Notes</Label>
                <Input
                  id="en-notes"
                  value={editNotes}
                  onChange={(e) => setEditNotes(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <div className="flex justify-end gap-2 sm:col-span-3">
                <Button type="button" variant="outline" onClick={() => hydrate(note)}>
                  Reset
                </Button>
                <Button type="submit" disabled={busy} className="min-h-[44px] sm:min-h-0">
                  <Save className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  Save Header
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle>Note Lines</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[780px] text-left text-xs">
              <thead>
                <tr className="border-b border-border text-muted-foreground">
                  <th className="py-2 pr-3">#</th>
                  <th className="py-2 pr-3">Description / Type</th>
                  <th className="py-2 pr-3 text-right">Qty</th>
                  <th className="py-2 pr-3 text-right">Unit Price</th>
                  <th className="py-2 pr-3 text-right">Taxable</th>
                  <th className="py-2 pr-3 text-right">Tax / ITC</th>
                  <th className="py-2 pr-3 text-right">GRNI / PPV</th>
                  <th className="py-2 text-right">Line Total</th>
                </tr>
              </thead>
              <tbody>
                {note.lines.map((ln) => (
                  <tr key={ln.id} className="border-b border-border/50 last:border-0">
                    <td className="py-2.5 pr-3 font-mono">{ln.line_number}</td>
                    <td className="py-2.5 pr-3">
                      <p className="font-medium text-foreground">{ln.description}</p>
                      <span className="text-[11px] text-muted-foreground">
                        {ln.is_quantity_settlement ? "RTS quantity settlement" : "Price/tax only"}
                      </span>
                    </td>
                    <td className="py-2.5 pr-3 text-right font-mono tabular-nums">{ln.quantity}</td>
                    <td className="py-2.5 pr-3 text-right font-mono tabular-nums">{ln.unit_price}</td>
                    <td className="py-2.5 pr-3 text-right font-mono tabular-nums">{ln.taxable_amount}</td>
                    <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                      <div>{ln.tax_amount}</div>
                      <div className="text-[11px] text-muted-foreground">{ln.itc_eligibility}</div>
                    </td>
                    <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                      <div>GRNI: {ln.grni_amount}</div>
                      <div className="text-muted-foreground">PPV: {ln.ppv_amount}</div>
                    </td>
                    <td className="py-2.5 text-right font-mono font-medium tabular-nums">
                      {ln.line_total}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>

      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Server Totals</CardTitle>
          </CardHeader>
          <CardContent className="space-y-1.5 text-xs">
            <div className="flex justify-between">
              <span className="text-muted-foreground">Taxable Subtotal</span>
              <span className="font-mono tabular-nums">{note.currency} {note.taxable_subtotal}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">CGST / SGST / IGST</span>
              <span className="font-mono tabular-nums">
                {note.cgst_total} / {note.sgst_total} / {note.igst_total}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">Eligible ITC / Blocked ITC</span>
              <span className="font-mono tabular-nums">
                {note.eligible_itc_total} / {note.ineligible_itc_total}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">PPV Total / Round-off</span>
              <span className="font-mono tabular-nums">
                {note.ppv_total} / {note.round_off_amount}
              </span>
            </div>
            <div className="flex justify-between border-t border-border pt-2 text-sm font-semibold">
              <span>Grand Total</span>
              <span className="font-mono tabular-nums">{note.currency} {note.grand_total}</span>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Audit Metadata</CardTitle>
          </CardHeader>
          <CardContent className="space-y-1.5 text-xs text-muted-foreground">
            <p>
              Creator: <span className="font-mono">{note.creator_membership_id}</span>
            </p>
            {note.posted_at ? (
              <p>
                Posted: <span className="font-mono">{note.posted_at}</span> by{" "}
                <span className="font-mono">{note.posted_by_membership_id}</span>
              </p>
            ) : null}
            {note.voided_at ? (
              <p>
                Voided: <span className="font-mono">{note.voided_at}</span> by{" "}
                <span className="font-mono">{note.voided_by_membership_id}</span>
              </p>
            ) : null}
          </CardContent>
        </Card>
      </div>

      <ConfirmDialog
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        onConfirm={() => void handleDelete()}
        title="Delete draft AP note?"
        description="Draft notes have no GL or settlement impact."
        confirmLabel="Delete draft"
        variant="danger"
        loading={deleteMutation.isPending}
      />

      <Modal
        open={postOpen}
        onClose={() => setPostOpen(false)}
        title="Post AP Note"
        description="Posting assigns an immutable note number, posts the GL journal, and locks the note permanently."
      >
        <form onSubmit={(e) => void handlePost(e)} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="npost-confirm">Type POST to confirm *</Label>
            <Input
              id="npost-confirm"
              required
              value={postConfirm}
              onChange={(e) => setPostConfirm(e.target.value)}
              placeholder="POST"
              className="min-h-[44px] font-mono sm:min-h-0"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="npost-override">Closed-period override reason (optional)</Label>
            <Input
              id="npost-override"
              value={postOverride}
              onChange={(e) => setPostOverride(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            />
          </div>
          <div className="flex justify-end gap-2 border-t border-border pt-4">
            <Button type="button" variant="outline" onClick={() => setPostOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={postMutation.isPending || postConfirm.trim().toUpperCase() !== "POST"}
              className="min-h-[44px] sm:min-h-0"
            >
              Confirm & Post
            </Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={voidOpen}
        onClose={() => setVoidOpen(false)}
        title="Void Posted AP Note"
        description="Voiding reverses the GL journal and frees any settled RTS quantities."
      >
        <form onSubmit={(e) => void handleVoid(e)} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="nvoid-date">Void Date *</Label>
            <Input
              id="nvoid-date"
              type="date"
              required
              value={voidDate}
              onChange={(e) => setVoidDate(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="nvoid-reason">Void Reason *</Label>
            <Input
              id="nvoid-reason"
              required
              minLength={3}
              maxLength={500}
              value={voidReason}
              onChange={(e) => setVoidReason(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="nvoid-override">Closed-period override reason (optional)</Label>
            <Input
              id="nvoid-override"
              value={voidOverride}
              onChange={(e) => setVoidOverride(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="nvoid-confirm">Type VOID to confirm *</Label>
            <Input
              id="nvoid-confirm"
              required
              value={voidConfirm}
              onChange={(e) => setVoidConfirm(e.target.value)}
              placeholder="VOID"
              className="min-h-[44px] font-mono sm:min-h-0"
            />
          </div>
          <div className="flex justify-end gap-2 border-t border-border pt-4">
            <Button type="button" variant="outline" onClick={() => setVoidOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              variant="danger"
              disabled={voidMutation.isPending || voidConfirm.trim().toUpperCase() !== "VOID"}
              className="min-h-[44px] sm:min-h-0"
            >
              Confirm Void
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
