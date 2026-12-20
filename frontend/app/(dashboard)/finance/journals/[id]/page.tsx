"use client";

import {
  CheckCircle2,
  Lock,
  RotateCcw,
  Save,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useMemo, useState, type FormEvent } from "react";

import {
  FINANCE_PERMS,
  FinanceFeedback,
  JournalStatusBadge,
  computeJournalTotalsExact,
} from "@/components/finance/finance-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import {
  JournalLinesEditor,
  type JournalDraftLine,
} from "@/components/finance/journal-lines-editor";
import { PageHeader } from "@/components/layout/page-header";
import { formatMoney, useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { DateInput } from "@/components/ui/date-input";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import {
  useDeleteJournal,
  useFinanceAccounts,
  useFinanceJournalDetail,
  useFinanceSettings,
  usePostJournal,
  useReverseJournal,
  useUpdateJournal,
} from "@/hooks/use-finance";
import { toast } from "@/stores/toast-store";
import type { JournalEntryDetailRead } from "@/types/finance";

function mapEntryLines(entry: JournalEntryDetailRead): JournalDraftLine[] {
  return entry.lines.map((ln) => ({
    key: ln.id,
    account_id: ln.account_id,
    debit_amount: ln.debit_amount === "0.00" ? "" : ln.debit_amount,
    credit_amount: ln.credit_amount === "0.00" ? "" : ln.credit_amount,
    memo: ln.memo ?? "",
  }));
}

export default function JournalDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const entryId = params.id ?? "";
  const { context, hasPermission } = useAuth();

  const canUpdate = hasPermission(FINANCE_PERMS.JOURNALS_UPDATE);
  const canPost = hasPermission(FINANCE_PERMS.JOURNALS_POST);
  const canReverse = hasPermission(FINANCE_PERMS.JOURNALS_REVERSE);
  const canPostClosed = hasPermission(FINANCE_PERMS.PERIODS_POST_CLOSED);
  const canReadSettings = hasPermission(FINANCE_PERMS.SETTINGS_READ);
  const canReadAccounts = hasPermission(FINANCE_PERMS.ACCOUNTS_READ);

  const detailQuery = useFinanceJournalDetail(entryId);
  const settingsQuery = useFinanceSettings(canReadSettings);
  const accountsQuery = useFinanceAccounts(
    { is_group: false, is_active: true, limit: 100 },
    canReadAccounts
  );

  const updateMutation = useUpdateJournal();
  const deleteMutation = useDeleteJournal();
  const postMutation = usePostJournal();
  const reverseMutation = useReverseJournal();
  const postIntent = useIdempotencyIntent();
  const reverseIntent = useIdempotencyIntent();

  const [postingDate, setPostingDate] = useState("");
  const [description, setDescription] = useState("");
  const [reference, setReference] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<JournalDraftLine[]>([]);
  const [errorObj, setErrorObj] = useState<unknown>(null);

  const [postModalOpen, setPostModalOpen] = useState(false);
  const [overrideReason, setOverrideReason] = useState("");
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [reverseOpen, setReverseOpen] = useState(false);
  const [reversalDate, setReversalDate] = useState(() =>
    new Date().toISOString().slice(0, 10)
  );
  const [reversalReason, setReversalReason] = useState("");
  const [revOverrideReason, setRevOverrideReason] = useState("");

  function resetDraftFromServer(serverEntry: JournalEntryDetailRead) {
    setPostingDate(serverEntry.posting_date);
    setDescription(serverEntry.description);
    setReference(serverEntry.reference ?? "");
    setNotes(serverEntry.notes ?? "");
    setLines(mapEntryLines(serverEntry));
  }

  useEffect(() => {
    if (detailQuery.data) {
      resetDraftFromServer(detailQuery.data);
    }
  }, [detailQuery.data]);

  const entry = detailQuery.data;
  const isDraft = entry?.status === "draft";
  const isSelfCreated =
    Boolean(entry) &&
    entry?.creator_membership_id === context?.active_organization?.membership_id;
  const sodBlocked =
    Boolean(isDraft) &&
    isSelfCreated &&
    settingsQuery.data?.allow_self_posting_journal === false;

  const leafAccounts = useMemo(
    () => accountsQuery.data?.items ?? [],
    [accountsQuery.data?.items]
  );
  const balance = computeJournalTotalsExact(lines);

  async function handleReloadLatest() {
    setErrorObj(null);
    const refreshed = await detailQuery.refetch();
    if (refreshed.data) {
      resetDraftFromServer(refreshed.data);
    }
  }

  async function handleSaveDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!entry || !isDraft) return;
    setErrorObj(null);
    if (
      balance.hasInvalidAmount ||
      balance.hasLineOverflow ||
      balance.hasTotalOverflow ||
      balance.hasDualOrZeroLine
    ) {
      setErrorObj(new Error("Fix invalid or overflowing line amounts before saving."));
      return;
    }
    try {
      const updated = await updateMutation.mutateAsync({
        entryId: entry.id,
        payload: {
          expected_version: entry.version,
          posting_date: postingDate,
          description: description.trim(),
          reference: reference.trim() || null,
          notes: notes.trim() || null,
          lines: lines.map((ln) => ({
            account_id: ln.account_id,
            debit_amount: ln.debit_amount.trim() || "0.00",
            credit_amount: ln.credit_amount.trim() || "0.00",
            memo: ln.memo.trim() || null,
          })),
        },
      });
      resetDraftFromServer(updated);
      toast({ title: `Draft ${updated.entry_number} saved.`, variant: "success" });
    } catch (err) {
      setErrorObj(err);
    }
  }

  async function handlePost() {
    if (!entry) return;
    setErrorObj(null);
    try {
      const posted = await postIntent.runOnce((idempotencyKey) =>
        postMutation.mutateAsync({
          entryId: entry.id,
          payload: {
            expected_version: entry.version,
            closed_period_override_reason: overrideReason.trim() || null,
          },
          idempotencyKey,
        })
      );
      if (posted) {
        toast({ title: `${posted.entry_number} posted to GL.`, variant: "success" });
        setPostModalOpen(false);
        setOverrideReason("");
      }
    } catch (err) {
      setErrorObj(err);
      setPostModalOpen(false);
    }
  }

  async function handleDelete() {
    if (!entry) return;
    setErrorObj(null);
    try {
      await deleteMutation.mutateAsync({
        entryId: entry.id,
        expectedVersion: entry.version,
      });
      toast({ title: `Draft ${entry.entry_number} deleted.`, variant: "success" });
      router.push("/finance/journals");
    } catch (err) {
      setErrorObj(err);
      setDeleteOpen(false);
    }
  }

  async function handleReverseSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!entry) return;
    setErrorObj(null);
    try {
      const rev = await reverseIntent.runOnce((idempotencyKey) =>
        reverseMutation.mutateAsync({
          entryId: entry.id,
          payload: {
            expected_version: entry.version,
            reversal_date: reversalDate,
            reason: reversalReason.trim(),
            closed_period_override_reason: revOverrideReason.trim() || null,
          },
          idempotencyKey,
        })
      );
      if (rev) {
        toast({
          title: `Created reversal entry ${rev.entry_number}.`,
          variant: "success",
        });
        setReverseOpen(false);
        router.push(`/finance/journals/${rev.id}`);
      }
    } catch (err) {
      setErrorObj(err);
    }
  }

  return (
    <FinanceRouteGuard
      permission={FINANCE_PERMS.JOURNALS_READ}
      title="Journal Entry Detail"
    >
      <div className="space-y-6">
        <Breadcrumbs
          items={[
            { label: "Finance", href: "/finance" },
            { label: "Journal Entries", href: "/finance/journals" },
            { label: entry?.entry_number ?? "Detail" },
          ]}
        />

        {detailQuery.isLoading ? (
          <Skeleton className="h-72 w-full" />
        ) : detailQuery.isError || !entry ? (
          <ErrorState
            title="Unable to load journal entry"
            message={
              detailQuery.error instanceof Error
                ? detailQuery.error.message
                : "Journal entry not found."
            }
            onRetry={() => void detailQuery.refetch()}
          />
        ) : (
          <>
            <PageHeader
              title={entry.entry_number}
              description={`${entry.source_module.replace(/_/g, " ")} · Period ${entry.fiscal_period_code ?? "—"} · v${entry.version}`}
              actions={
                <div className="flex flex-wrap items-center gap-2">
                  <JournalStatusBadge status={entry.status} />
                  {isDraft && canPost ? (
                    <Button
                      type="button"
                      className="min-h-[44px] sm:min-h-0"
                      disabled={!balance.isBalanced || sodBlocked || postMutation.isPending}
                      onClick={() => {
                        postIntent.resetKey();
                        setErrorObj(null);
                        setPostModalOpen(true);
                      }}
                    >
                      <CheckCircle2 className="mr-1.5 h-4 w-4" />
                      Post Entry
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
                  {entry.status === "posted" && !entry.reverses_entry_id && canReverse ? (
                    <Button
                      type="button"
                      variant="outline"
                      className="min-h-[44px] sm:min-h-0"
                      onClick={() => {
                        reverseIntent.resetKey();
                        setErrorObj(null);
                        setReversalReason("");
                        setRevOverrideReason("");
                        setReverseOpen(true);
                      }}
                    >
                      <RotateCcw className="mr-1.5 h-4 w-4" />
                      Reverse Entry
                    </Button>
                  ) : null}
                </div>
              }
            />

            <FinanceFeedback
              error={errorObj}
              fallback="Journal operation failed."
              onReload={() => void handleReloadLatest()}
            />

            {!isDraft ? (
              <div
                role="note"
                className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface-subtle px-4 py-3 text-sm text-foreground"
              >
                <div className="flex items-center gap-2">
                  <Lock className="h-4 w-4 shrink-0 text-muted-foreground" />
                  <span>
                    This entry is <strong>{entry.status}</strong> and permanently immutable. Corrections require a reversal entry.
                  </span>
                </div>
                <div className="flex flex-wrap gap-3 text-xs">
                  {entry.reverses_entry_id ? (
                    <Link
                      href={`/finance/journals/${entry.reverses_entry_id}`}
                      className="font-medium text-brand hover:underline"
                    >
                      View original entry
                    </Link>
                  ) : null}
                  {entry.reversed_by_entry_id ? (
                    <Link
                      href={`/finance/journals/${entry.reversed_by_entry_id}`}
                      className="font-medium text-brand hover:underline"
                    >
                      View reversal entry
                    </Link>
                  ) : null}
                </div>
              </div>
            ) : null}

            {sodBlocked ? (
              <div
                role="note"
                className="flex items-start gap-2.5 rounded-lg border border-warning-border bg-warning-subtle px-4 py-3 text-sm text-warning-subtle-foreground"
              >
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
                <span>
                  Segregation of Duties: You created this draft and cannot post it yourself. Ask another authorized user to post, or enable <code>allow_self_posting_journal</code> in Organization Settings.
                </span>
              </div>
            ) : null}

            <Card>
              <CardHeader>
                <CardTitle className="text-base">
                  {isDraft ? "Edit Draft Journal" : "Posted Journal Details"}
                </CardTitle>
              </CardHeader>
              <CardContent>
                {isDraft && canUpdate ? (
                  <form
                    onSubmit={(e) => void handleSaveDraft(e)}
                    className="space-y-4"
                  >
                    <div className="grid gap-4 sm:grid-cols-3">
                      <div className="space-y-1.5">
                        <Label htmlFor="je-edit-date">Posting Date</Label>
                        <DateInput
                          id="je-edit-date"
                          value={postingDate}
                          onChange={(e) => setPostingDate(e.target.value)}
                          required
                          className="min-h-[44px] sm:min-h-0"
                        />
                      </div>
                      <div className="space-y-1.5">
                        <Label htmlFor="je-edit-ref">Reference</Label>
                        <Input
                          id="je-edit-ref"
                          value={reference}
                          onChange={(e) => setReference(e.target.value)}
                          maxLength={100}
                          className="min-h-[44px] sm:min-h-0"
                        />
                      </div>
                      <div className="space-y-1.5">
                        <Label>Currency</Label>
                        <div className="flex h-10 items-center rounded-md border border-border bg-surface-subtle px-3 text-sm font-medium tabular-nums">
                          {entry.currency}
                        </div>
                      </div>
                    </div>

                    <div className="space-y-1.5">
                      <Label htmlFor="je-edit-desc">Description</Label>
                      <Input
                        id="je-edit-desc"
                        value={description}
                        onChange={(e) => setDescription(e.target.value)}
                        required
                        maxLength={500}
                        className="min-h-[44px] sm:min-h-0"
                      />
                    </div>

                    <div className="space-y-1.5">
                      <Label htmlFor="je-edit-notes">Notes (optional)</Label>
                      <Input
                        id="je-edit-notes"
                        value={notes}
                        onChange={(e) => setNotes(e.target.value)}
                        className="min-h-[44px] sm:min-h-0"
                      />
                    </div>

                    <JournalLinesEditor
                      lines={lines}
                      leafAccounts={leafAccounts}
                      currency={entry.currency}
                      onChange={setLines}
                    />

                    <div className="flex justify-end gap-2">
                      <Button
                        type="submit"
                        className="min-h-[44px] sm:min-h-0"
                        disabled={updateMutation.isPending}
                      >
                        <Save className="mr-1.5 h-4 w-4" />
                        {updateMutation.isPending ? "Saving..." : "Save Draft"}
                      </Button>
                    </div>
                  </form>
                ) : (
                  <div className="space-y-5">
                    <div className="grid gap-4 text-sm sm:grid-cols-3">
                      <div>
                        <p className="text-xs text-muted-foreground">Posting Date</p>
                        <p className="mt-0.5 font-medium tabular-nums">{entry.posting_date}</p>
                      </div>
                      <div>
                        <p className="text-xs text-muted-foreground">Currency</p>
                        <p className="mt-0.5 font-medium tabular-nums">{entry.currency}</p>
                      </div>
                      <div>
                        <p className="text-xs text-muted-foreground">Reference</p>
                        <p className="mt-0.5 font-medium">{entry.reference ?? "—"}</p>
                      </div>
                      <div className="sm:col-span-3">
                        <p className="text-xs text-muted-foreground">Description</p>
                        <p className="mt-0.5 font-medium">{entry.description}</p>
                      </div>
                      {entry.closed_period_override_reason ? (
                        <div className="sm:col-span-3">
                          <Badge variant="warning">Soft-Close Override</Badge>
                          <p className="mt-1 text-xs text-muted-foreground">
                            {entry.closed_period_override_reason}
                          </p>
                        </div>
                      ) : null}
                    </div>

                    <div className="overflow-x-auto rounded-lg border border-border">
                      <table className="w-full min-w-[640px] text-left text-sm">
                        <thead className="border-b border-border bg-surface-subtle text-xs font-medium uppercase tracking-wide text-muted-foreground">
                          <tr>
                            <th className="px-4 py-2.5">#</th>
                            <th className="px-4 py-2.5">Account</th>
                            <th className="px-4 py-2.5">Memo</th>
                            <th className="px-4 py-2.5 text-right">Debit</th>
                            <th className="px-4 py-2.5 text-right">Credit</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border">
                          {entry.lines.map((ln) => (
                            <tr key={ln.id}>
                              <td className="px-4 py-2.5 tabular-nums text-muted-foreground">
                                {ln.line_number}
                              </td>
                              <td className="px-4 py-2.5">
                                <span className="mr-2 font-mono text-xs text-muted-foreground tabular-nums">
                                  {ln.account_code}
                                </span>
                                {ln.account_name}
                              </td>
                              <td className="px-4 py-2.5 text-muted-foreground">
                                {ln.memo ?? "—"}
                              </td>
                              <td className="px-4 py-2.5 text-right font-medium tabular-nums">
                                {formatMoney(ln.debit_amount, ln.currency)}
                              </td>
                              <td className="px-4 py-2.5 text-right font-medium tabular-nums">
                                {formatMoney(ln.credit_amount, ln.currency)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                        <tfoot className="border-t border-border bg-surface-subtle font-semibold">
                          <tr>
                            <td colSpan={3} className="px-4 py-2.5 text-right">
                              Totals
                            </td>
                            <td className="px-4 py-2.5 text-right tabular-nums">
                              {formatMoney(entry.total_debit, entry.currency)}
                            </td>
                            <td className="px-4 py-2.5 text-right tabular-nums">
                              {formatMoney(entry.total_credit, entry.currency)}
                            </td>
                          </tr>
                        </tfoot>
                      </table>
                    </div>
                  </div>
                )}
              </CardContent>
            </Card>

            <Modal
              open={postModalOpen}
              onClose={() => setPostModalOpen(false)}
              title={`Post ${entry.entry_number}`}
            >
              <div className="space-y-4">
                <p className="text-sm text-muted-foreground">
                  Posting locks this journal permanently. Future corrections must use a reversal entry.
                </p>
                {canPostClosed ? (
                  <div className="space-y-1.5">
                    <Label htmlFor="post-override-reason">
                      Soft-closed period override reason (only if period is soft-closed)
                    </Label>
                    <Input
                      id="post-override-reason"
                      value={overrideReason}
                      onChange={(e) => setOverrideReason(e.target.value)}
                      maxLength={255}
                      className="min-h-[44px] sm:min-h-0"
                    />
                  </div>
                ) : null}
                <div className="flex justify-end gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    className="min-h-[44px] sm:min-h-0"
                    onClick={() => setPostModalOpen(false)}
                  >
                    Cancel
                  </Button>
                  <Button
                    type="button"
                    className="min-h-[44px] sm:min-h-0"
                    disabled={postMutation.isPending}
                    onClick={() => void handlePost()}
                  >
                    Confirm Post
                  </Button>
                </div>
              </div>
            </Modal>

            <Modal
              open={reverseOpen}
              onClose={() => setReverseOpen(false)}
              title={`Reverse ${entry.entry_number}`}
            >
              <form onSubmit={(e) => void handleReverseSubmit(e)} className="space-y-4">
                <FinanceFeedback
                  error={errorObj}
                  fallback="Unable to reverse entry."
                  onReload={() => void handleReloadLatest()}
                />
                <div className="space-y-1.5">
                  <Label htmlFor="rev-date">Reversal Posting Date</Label>
                  <DateInput
                    id="rev-date"
                    value={reversalDate}
                    onChange={(e) => setReversalDate(e.target.value)}
                    required
                    className="min-h-[44px] sm:min-h-0"
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="rev-reason">Reversal Reason (required)</Label>
                  <Input
                    id="rev-reason"
                    value={reversalReason}
                    onChange={(e) => setReversalReason(e.target.value)}
                    minLength={3}
                    maxLength={255}
                    required
                    className="min-h-[44px] sm:min-h-0"
                  />
                </div>
                {canPostClosed ? (
                  <div className="space-y-1.5">
                    <Label htmlFor="rev-override-reason">
                      Soft-closed override reason (optional)
                    </Label>
                    <Input
                      id="rev-override-reason"
                      value={revOverrideReason}
                      onChange={(e) => setRevOverrideReason(e.target.value)}
                      maxLength={255}
                      className="min-h-[44px] sm:min-h-0"
                    />
                  </div>
                ) : null}
                <div className="flex justify-end gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    className="min-h-[44px] sm:min-h-0"
                    onClick={() => setReverseOpen(false)}
                  >
                    Cancel
                  </Button>
                  <Button
                    type="submit"
                    variant="danger"
                    className="min-h-[44px] sm:min-h-0"
                    disabled={reverseMutation.isPending || reversalReason.trim().length < 3}
                  >
                    Confirm Reversal
                  </Button>
                </div>
              </form>
            </Modal>

            <ConfirmDialog
              open={deleteOpen}
              onClose={() => setDeleteOpen(false)}
              onConfirm={() => void handleDelete()}
              title={`Delete draft ${entry.entry_number}?`}
              description="Only unposted draft journal entries can be soft-deleted."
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
