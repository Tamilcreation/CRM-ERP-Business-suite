"use client";

import {
  Ban,
  CheckCircle2,
  Lock,
  Plus,
  RotateCcw,
  Save,
  Send,
  Undo2,
  XCircle,
} from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { formatCents, parseMoneyToCents } from "@/components/finance/finance-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import {
  BANK_PAYMENT_METHODS,
  PaymentsCaNotice,
  PaymentsFeedback,
  PaymentStatusBadge,
  RECEIPTS_PERMS,
  computeAllocationSummary,
  paymentMethodLabel,
} from "@/components/finance/payments-helpers";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import {
  useAllocateReceipt,
  useArOpenItems,
  useCancelReceipt,
  usePaymentAccounts,
  usePostReceipt,
  useReceipt,
  useRejectReceipt,
  useReverseReceipt,
  useSubmitReceipt,
  useUnapplyReceiptAllocation,
  useUpdateReceipt,
} from "@/hooks/use-payments";
import { toast } from "@/stores/toast-store";
import type { PaymentMethod, ReceiptAllocationRead } from "@/types/payments";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export default function ReceiptDetailPage() {
  return (
    <FinanceRouteGuard permission={RECEIPTS_PERMS.READ} title="Customer Receipt Detail">
      <ReceiptDetailContent />
    </FinanceRouteGuard>
  );
}

function ReceiptDetailContent() {
  const params = useParams<{ id: string }>();
  const receiptId = params?.id ?? "";
  const { hasPermission } = useAuth();

  const canUpdate = hasPermission(RECEIPTS_PERMS.UPDATE);
  const canSubmit = hasPermission(RECEIPTS_PERMS.SUBMIT);
  const canPost = hasPermission(RECEIPTS_PERMS.POST);
  const canAllocate = hasPermission(RECEIPTS_PERMS.ALLOCATE);
  const canUnapply = hasPermission(RECEIPTS_PERMS.UNAPPLY);
  const canReverse = hasPermission(RECEIPTS_PERMS.REVERSE);

  const receiptQuery = useReceipt(receiptId);
  const accountsQuery = usePaymentAccounts(true, canUpdate);
  const receipt = receiptQuery.data;

  const updateMutation = useUpdateReceipt();
  const submitMutation = useSubmitReceipt();
  const rejectMutation = useRejectReceipt();
  const cancelMutation = useCancelReceipt();
  const postMutation = usePostReceipt();
  const allocateMutation = useAllocateReceipt();
  const unapplyMutation = useUnapplyReceiptAllocation();
  const reverseMutation = useReverseReceipt();

  const submitIntent = useIdempotencyIntent();
  const rejectIntent = useIdempotencyIntent();
  const cancelIntent = useIdempotencyIntent();
  const postIntent = useIdempotencyIntent();
  const allocIntent = useIdempotencyIntent();
  const unapplyIntent = useIdempotencyIntent();
  const reverseIntent = useIdempotencyIntent();

  const isDraft = receipt?.status === "draft";
  const isSubmitted = receipt?.status === "submitted";
  const isPosted = receipt?.status === "posted";
  const isReversed = receipt?.status === "reversed";

  // Draft edit fields
  const [loadedVersion, setLoadedVersion] = useState<number | null>(null);
  const [editDate, setEditDate] = useState("");
  const [editGross, setEditGross] = useState("");
  const [editMethod, setEditMethod] = useState<PaymentMethod>("bank_transfer");
  const [editPayAcctId, setEditPayAcctId] = useState("");
  const [editCanonTx, setEditCanonTx] = useState("");
  const [editVoucher, setEditVoucher] = useState("");
  const [editRawRef, setEditRawRef] = useState("");
  const [editEvidence, setEditEvidence] = useState("");
  const [editMemo, setEditMemo] = useState("");

  const [actionError, setActionError] = useState<unknown>(null);

  // Modals
  const [rejectOpen, setRejectOpen] = useState(false);
  const [rejectReason, setRejectReason] = useState("");
  const [cancelOpen, setCancelOpen] = useState(false);
  const [postOpen, setPostOpen] = useState(false);
  const [confirmAdvance, setConfirmAdvance] = useState(false);
  const [postOverride, setPostOverride] = useState("");

  // Apply available advance modal
  const [allocOpen, setAllocOpen] = useState(false);
  const [allocDate, setAllocDate] = useState(todayIso());
  const [allocReason, setAllocReason] = useState("");
  const [allocOverride, setAllocOverride] = useState("");
  const [allocAmounts, setAllocAmounts] = useState<Record<string, string>>({});

  // Full unapply modal
  const [unapplyTarget, setUnapplyTarget] = useState<ReceiptAllocationRead | null>(null);
  const [unapplyDate, setUnapplyDate] = useState(todayIso());
  const [unapplyReason, setUnapplyReason] = useState("");
  const [unapplyOverride, setUnapplyOverride] = useState("");

  // Reverse modal
  const [reverseOpen, setReverseOpen] = useState(false);
  const [reverseDate, setReverseDate] = useState(todayIso());
  const [reverseReason, setReverseReason] = useState("");
  const [reverseOverride, setReverseOverride] = useState("");

  const openItemsQuery = useArOpenItems(
    allocDate,
    receipt?.crm_account_id ?? "",
    false,
    Boolean(allocOpen && receipt?.crm_account_id && allocDate)
  );

  useEffect(() => {
    if (!receipt || loadedVersion !== null) return;
    setEditDate(receipt.effective_date);
    setEditGross(receipt.gross_amount);
    setEditMethod(receipt.method as PaymentMethod);
    setEditPayAcctId(receipt.payment_account_id);
    setEditCanonTx(receipt.canonical_transaction_id ?? "");
    setEditVoucher(receipt.cash_voucher_no ?? "");
    setEditRawRef(receipt.raw_reference ?? "");
    setEditEvidence(receipt.evidence_ref ?? "");
    setEditMemo(receipt.memo ?? "");
    setLoadedVersion(receipt.version);
  }, [receipt, loadedVersion]);

  async function handleReloadLatest() {
    setActionError(null);
    const res = await receiptQuery.refetch();
    if (res.data) {
      setLoadedVersion(null);
      setEditDate(res.data.effective_date);
      setEditGross(res.data.gross_amount);
      setEditMethod(res.data.method as PaymentMethod);
      setEditPayAcctId(res.data.payment_account_id);
      setEditCanonTx(res.data.canonical_transaction_id ?? "");
      setEditVoucher(res.data.cash_voucher_no ?? "");
      setEditRawRef(res.data.raw_reference ?? "");
      setEditEvidence(res.data.evidence_ref ?? "");
      setEditMemo(res.data.memo ?? "");
    }
  }

  async function handleSaveDraft(e: FormEvent) {
    e.preventDefault();
    if (!receipt) return;
    setActionError(null);
    const isBank = BANK_PAYMENT_METHODS.has(editMethod);
    try {
      const updated = await updateMutation.mutateAsync({
        receiptId: receipt.id,
        payload: {
          expected_version: receipt.version,
          payment_account_id: editPayAcctId || null,
          effective_date: editDate || null,
          method: editMethod,
          gross_amount: editGross.trim(),
          canonical_transaction_id: isBank ? editCanonTx.trim() || null : null,
          cash_voucher_no: !isBank ? editVoucher.trim() || null : null,
          raw_reference: editRawRef.trim() || null,
          evidence_ref: editEvidence.trim() || null,
          memo: editMemo.trim() || null,
        },
      });
      setLoadedVersion(updated.version);
      toast({ title: "Receipt draft saved.", variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleSubmit() {
    if (!receipt) return;
    setActionError(null);
    try {
      await submitIntent.runOnce(async (key) =>
        submitMutation.mutateAsync({
          receiptId: receipt.id,
          payload: { expected_version: receipt.version },
          idempotencyKey: key,
        })
      );
      toast({ title: "Submitted for independent review.", variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleReject(e: FormEvent) {
    e.preventDefault();
    if (!receipt || rejectReason.trim().length < 3) return;
    setActionError(null);
    try {
      await rejectIntent.runOnce(async (key) =>
        rejectMutation.mutateAsync({
          receiptId: receipt.id,
          payload: { expected_version: receipt.version, reason: rejectReason.trim() },
          idempotencyKey: key,
        })
      );
      setRejectOpen(false);
      setRejectReason("");
      toast({ title: "Returned to draft for revision.", variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleCancel() {
    if (!receipt) return;
    setActionError(null);
    try {
      await cancelIntent.runOnce(async (key) =>
        cancelMutation.mutateAsync({
          receiptId: receipt.id,
          payload: { expected_version: receipt.version },
          idempotencyKey: key,
        })
      );
      setCancelOpen(false);
      toast({ title: "Receipt draft cancelled.", variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handlePost(e: FormEvent) {
    e.preventDefault();
    if (!receipt) return;
    setActionError(null);
    try {
      await postIntent.runOnce(async (key) =>
        postMutation.mutateAsync({
          receiptId: receipt.id,
          payload: {
            expected_version: receipt.version,
            confirm_unallocated_advance: confirmAdvance,
            closed_period_override_reason: postOverride.trim() || null,
          },
          idempotencyKey: key,
        })
      );
      setPostOpen(false);
      setPostOverride("");
      toast({ title: "Customer receipt posted atomically.", variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  const openItems = openItemsQuery.data?.items ?? [];
  const selectedAllocs = openItems
    .filter((inv) => (allocAmounts[inv.invoice_id] ?? "").trim() !== "")
    .map((inv) => ({
      invoice_id: inv.invoice_id,
      amount: (allocAmounts[inv.invoice_id] ?? "").trim(),
      maxAmount: inv.outstanding_amount,
      settlement_version: inv.settlement_version,
    }));
  const allocSummary = computeAllocationSummary(
    receipt?.available_advance ?? "0.00",
    selectedAllocs
  );

  async function handleAllocate(e: FormEvent) {
    e.preventDefault();
    if (!receipt || selectedAllocs.length === 0) return;
    setActionError(null);
    try {
      await allocIntent.runOnce(async (key) =>
        allocateMutation.mutateAsync({
          receiptId: receipt.id,
          payload: {
            expected_version: receipt.version,
            effective_date: allocDate,
            reason: allocReason.trim() || null,
            closed_period_override_reason: allocOverride.trim() || null,
            allocations: selectedAllocs.map((a) => ({
              invoice_id: a.invoice_id,
              amount: a.amount,
              expected_settlement_version: a.settlement_version,
            })),
          },
          idempotencyKey: key,
        })
      );
      setAllocOpen(false);
      setAllocAmounts({});
      setAllocReason("");
      setAllocOverride("");
      toast({ title: "Advance applied to invoice(s).", variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleUnapply(e: FormEvent) {
    e.preventDefault();
    if (!receipt || !unapplyTarget || unapplyReason.trim().length < 3) return;
    setActionError(null);
    try {
      await unapplyIntent.runOnce(async (key) =>
        unapplyMutation.mutateAsync({
          receiptId: receipt.id,
          allocationId: unapplyTarget.id,
          payload: {
            expected_version: receipt.version,
            effective_date: unapplyDate,
            reason: unapplyReason.trim(),
            closed_period_override_reason: unapplyOverride.trim() || null,
          },
          idempotencyKey: key,
        })
      );
      setUnapplyTarget(null);
      setUnapplyReason("");
      setUnapplyOverride("");
      toast({
        title: "Allocation unapplied back to customer advance (2410).",
        variant: "success",
      });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleReverse(e: FormEvent) {
    e.preventDefault();
    if (!receipt || reverseReason.trim().length < 3) return;
    setActionError(null);
    try {
      await reverseIntent.runOnce(async (key) =>
        reverseMutation.mutateAsync({
          receiptId: receipt.id,
          payload: {
            expected_version: receipt.version,
            effective_date: reverseDate,
            reason: reverseReason.trim(),
            closed_period_override_reason: reverseOverride.trim() || null,
          },
          idempotencyKey: key,
        })
      );
      setReverseOpen(false);
      setReverseReason("");
      setReverseOverride("");
      toast({
        title: "Receipt reversed; allocations unwound newest-first.",
        variant: "success",
      });
    } catch (err) {
      setActionError(err);
    }
  }

  const availCents = receipt ? (parseMoneyToCents(receipt.available_advance) ?? BigInt(0)) : BigInt(0);
  const pendingInitialTotalCents = (receipt?.pending_initial_allocations ?? []).reduce(
    (acc, row) => acc + (parseMoneyToCents(row["amount"] ?? "0") ?? BigInt(0)),
    BigInt(0)
  );
  const grossCents = receipt ? (parseMoneyToCents(receipt.gross_amount) ?? BigInt(0)) : BigInt(0);
  const hasPendingRemainder = grossCents > pendingInitialTotalCents;

  return (
    <div className="min-w-0 space-y-6">
      <Breadcrumbs
        items={[
          { label: "Finance", href: "/finance" },
          { label: "Customer Receipts", href: "/finance/receipts" },
          { label: receipt?.payment_number ?? "Draft Receipt" },
        ]}
      />

      {receiptQuery.isLoading ? (
        <Skeleton className="h-64 w-full" />
      ) : receiptQuery.isError || !receipt ? (
        <ErrorState
          message="Could not load customer receipt."
          onRetry={() => void receiptQuery.refetch()}
        />
      ) : (
        <>
          <PageHeader
            title={receipt.payment_number ?? "Draft Customer Receipt"}
            description={`Effective ${receipt.effective_date} · ${paymentMethodLabel(receipt.method)} · v${receipt.version}`}
            actions={
              <div className="flex flex-wrap items-center gap-2">
                <PaymentStatusBadge status={receipt.status} />
                {isDraft && canSubmit ? (
                  <Button
                    type="button"
                    className="min-h-[44px] sm:min-h-0"
                    disabled={submitMutation.isPending}
                    onClick={() => void handleSubmit()}
                  >
                    <Send className="mr-1.5 h-4 w-4" aria-hidden="true" />
                    Submit
                  </Button>
                ) : null}
                {(isDraft || isSubmitted) && canUpdate ? (
                  <Button
                    type="button"
                    variant="outline"
                    className="min-h-[44px] sm:min-h-0"
                    onClick={() => setCancelOpen(true)}
                  >
                    <XCircle className="mr-1.5 h-4 w-4" aria-hidden="true" />
                    Cancel Draft
                  </Button>
                ) : null}
                {isSubmitted && canPost ? (
                  <>
                    <Button
                      type="button"
                      variant="outline"
                      className="min-h-[44px] sm:min-h-0"
                      onClick={() => setRejectOpen(true)}
                    >
                      <Undo2 className="mr-1.5 h-4 w-4" aria-hidden="true" />
                      Reject
                    </Button>
                    <Button
                      type="button"
                      className="min-h-[44px] sm:min-h-0"
                      onClick={() => {
                        setConfirmAdvance(!hasPendingRemainder);
                        setPostOpen(true);
                      }}
                    >
                      <CheckCircle2 className="mr-1.5 h-4 w-4" aria-hidden="true" />
                      Post Receipt
                    </Button>
                  </>
                ) : null}
                {isPosted && canAllocate && availCents > BigInt(0) ? (
                  <Button
                    type="button"
                    variant="outline"
                    className="min-h-[44px] sm:min-h-0"
                    onClick={() => {
                      setAllocDate(todayIso());
                      setAllocAmounts({});
                      setAllocOpen(true);
                    }}
                  >
                    <Plus className="mr-1.5 h-4 w-4" aria-hidden="true" />
                    Apply Advance
                  </Button>
                ) : null}
                {isPosted && canReverse ? (
                  <Button
                    type="button"
                    variant="danger"
                    className="min-h-[44px] sm:min-h-0"
                    onClick={() => {
                      setReverseDate(todayIso());
                      setReverseOpen(true);
                    }}
                  >
                    <Ban className="mr-1.5 h-4 w-4" aria-hidden="true" />
                    Reverse Receipt
                  </Button>
                ) : null}
              </div>
            }
          />

          <PaymentsCaNotice />

          {isPosted || isReversed ? (
            <div
              role="status"
              className="flex items-start gap-2.5 rounded-lg border border-border bg-surface-subtle px-4 py-3 text-sm"
            >
              <Lock className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              <p>
                <strong>Immutable {receipt.status} receipt:</strong> Financial fields, movement
                identity, and posted events cannot be edited.{" "}
                {isReversed
                  ? `Reversed on ${receipt.reversal_date ?? "—"} (reason: ${receipt.reversal_reason ?? "—"}). The bank movement identity stays claimed permanently.`
                  : "Unapplying releases one allocation back to Customer Advance (2410); Reversing unwinds all active allocations newest-first and cancels the gross receipt."}
              </p>
            </div>
          ) : null}

          {receipt.rejection_reason && isDraft ? (
            <div className="rounded-lg border border-warning/40 bg-warning/10 px-4 py-3 text-sm">
              <strong>Returned for revision:</strong> {receipt.rejection_reason}
            </div>
          ) : null}

          <PaymentsFeedback
            error={actionError}
            fallback="Receipt action failed."
            onReload={() => void handleReloadLatest()}
          />

          <div className="grid gap-4 sm:grid-cols-3">
            <Card>
              <CardContent className="pt-4">
                <p className="text-xs text-muted-foreground">Gross Amount</p>
                <p className="mt-1 font-mono text-lg font-semibold tabular-nums">
                  {receipt.currency} {receipt.gross_amount}
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="pt-4">
                <p className="text-xs text-muted-foreground">Applied to Invoices</p>
                <p className="mt-1 font-mono text-lg font-semibold tabular-nums">
                  {receipt.currency} {receipt.allocated_amount}
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="pt-4">
                <p className="text-xs text-muted-foreground">Available Advance (2410)</p>
                <p className="mt-1 font-mono text-lg font-semibold tabular-nums">
                  {receipt.currency} {receipt.available_advance}
                </p>
              </CardContent>
            </Card>
          </div>

          {isDraft && canUpdate ? (
            <Card>
              <CardHeader>
                <CardTitle>Edit Draft Receipt</CardTitle>
              </CardHeader>
              <CardContent>
                <form className="space-y-4" onSubmit={(e) => void handleSaveDraft(e)}>
                  <div className="grid gap-4 md:grid-cols-2">
                    <div className="space-y-1">
                      <Label htmlFor="edRcptAcct">Payment Account</Label>
                      <Select
                        id="edRcptAcct"
                        value={editPayAcctId}
                        onChange={(e) => setEditPayAcctId(e.target.value)}
                        className="min-h-[44px] sm:min-h-0"
                      >
                        {(accountsQuery.data?.items ?? []).map((a) => (
                          <option key={a.id} value={a.id}>
                            {a.code} — {a.name}
                          </option>
                        ))}
                      </Select>
                    </div>
                    <div className="space-y-1">
                      <Label htmlFor="edRcptDate">Effective Date</Label>
                      <Input
                        id="edRcptDate"
                        type="date"
                        value={editDate}
                        onChange={(e) => setEditDate(e.target.value)}
                        className="min-h-[44px] sm:min-h-0"
                      />
                    </div>
                    <div className="space-y-1">
                      <Label htmlFor="edRcptMethod">Method</Label>
                      <Select
                        id="edRcptMethod"
                        value={editMethod}
                        onChange={(e) => setEditMethod(e.target.value as PaymentMethod)}
                        className="min-h-[44px] sm:min-h-0"
                      >
                        {["bank_transfer", "upi", "card", "cheque", "cash"].map((m) => (
                          <option key={m} value={m}>
                            {paymentMethodLabel(m)}
                          </option>
                        ))}
                      </Select>
                    </div>
                    <div className="space-y-1">
                      <Label htmlFor="edRcptGross">Gross Amount</Label>
                      <Input
                        id="edRcptGross"
                        inputMode="decimal"
                        value={editGross}
                        onChange={(e) => setEditGross(e.target.value)}
                        className="min-h-[44px] font-mono tabular-nums sm:min-h-0"
                      />
                    </div>
                    {BANK_PAYMENT_METHODS.has(editMethod) ? (
                      <div className="space-y-1">
                        <Label htmlFor="edCanonTx">Bank Transaction ID</Label>
                        <Input
                          id="edCanonTx"
                          value={editCanonTx}
                          onChange={(e) => setEditCanonTx(e.target.value)}
                          className="min-h-[44px] font-mono sm:min-h-0"
                        />
                      </div>
                    ) : (
                      <div className="space-y-1">
                        <Label htmlFor="edVoucher">Cash Voucher Number</Label>
                        <Input
                          id="edVoucher"
                          value={editVoucher}
                          onChange={(e) => setEditVoucher(e.target.value)}
                          className="min-h-[44px] font-mono sm:min-h-0"
                        />
                      </div>
                    )}
                    <div className="space-y-1">
                      <Label htmlFor="edRawRef">External Reference</Label>
                      <Input
                        id="edRawRef"
                        value={editRawRef}
                        onChange={(e) => setEditRawRef(e.target.value)}
                        className="min-h-[44px] sm:min-h-0"
                      />
                    </div>
                    <div className="space-y-1">
                      <Label htmlFor="edEv">Evidence Reference</Label>
                      <Input
                        id="edEv"
                        value={editEvidence}
                        onChange={(e) => setEditEvidence(e.target.value)}
                        className="min-h-[44px] sm:min-h-0"
                      />
                    </div>
                    <div className="space-y-1">
                      <Label htmlFor="edMemo">Memo</Label>
                      <Input
                        id="edMemo"
                        value={editMemo}
                        onChange={(e) => setEditMemo(e.target.value)}
                        className="min-h-[44px] sm:min-h-0"
                      />
                    </div>
                  </div>
                  <div className="flex justify-end">
                    <Button
                      type="submit"
                      className="min-h-[44px] sm:min-h-0"
                      disabled={updateMutation.isPending}
                    >
                      <Save className="mr-1.5 h-4 w-4" aria-hidden="true" />
                      {updateMutation.isPending ? "Saving..." : "Save Draft"}
                    </Button>
                  </div>
                </form>
              </CardContent>
            </Card>
          ) : (
            <Card>
              <CardHeader>
                <CardTitle>Receipt Reference &amp; Evidence</CardTitle>
              </CardHeader>
              <CardContent className="grid gap-3 text-sm sm:grid-cols-3">
                <div>
                  <span className="text-xs text-muted-foreground">Bank Tx ID / Voucher</span>
                  <p className="font-mono">
                    {receipt.canonical_transaction_id ?? receipt.cash_voucher_no ?? "—"}
                  </p>
                </div>
                <div>
                  <span className="text-xs text-muted-foreground">External Reference</span>
                  <p className="font-mono">{receipt.raw_reference ?? "—"}</p>
                </div>
                <div>
                  <span className="text-xs text-muted-foreground">Evidence Ref</span>
                  <p className="font-mono">{receipt.evidence_ref ?? "—"}</p>
                </div>
                <div className="sm:col-span-3">
                  <span className="text-xs text-muted-foreground">Memo</span>
                  <p>{receipt.memo ?? "—"}</p>
                </div>
              </CardContent>
            </Card>
          )}

          {receipt.allocations.length > 0 ? (
            <Card>
              <CardHeader>
                <CardTitle>Invoice Allocations</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-border text-xs uppercase text-muted-foreground">
                      <tr>
                        <th className="py-2 pr-3">Kind</th>
                        <th className="py-2 pr-3">Invoice</th>
                        <th className="py-2 pr-3">Date</th>
                        <th className="py-2 pr-3 text-right">Amount</th>
                        <th className="py-2 pr-3">Journal</th>
                        <th className="py-2 text-right">Action</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {receipt.allocations.map((a) => (
                        <tr key={a.id}>
                          <td className="py-2 pr-3">
                            <Badge
                              variant={a.allocation_kind === "apply" ? "success" : "danger"}
                            >
                              {a.allocation_kind.toUpperCase()}
                            </Badge>
                            {a.is_unapplied ? (
                              <span className="ml-1.5 text-xs text-muted-foreground">
                                (unapplied)
                              </span>
                            ) : null}
                          </td>
                          <td className="py-2 pr-3 font-mono text-xs">
                            <Link
                              href={`/finance/invoices/${a.invoice_id}`}
                              className="text-primary underline"
                            >
                              {a.invoice_id.slice(0, 8)}
                            </Link>
                          </td>
                          <td className="py-2 pr-3 font-mono text-xs">{a.effective_date}</td>
                          <td className="py-2 pr-3 text-right font-mono tabular-nums">
                            {receipt.currency} {a.amount}
                          </td>
                          <td className="py-2 pr-3 font-mono text-xs">
                            <Link
                              href={`/finance/journals/${a.journal_entry_id}`}
                              className="text-primary underline"
                            >
                              JE
                            </Link>
                          </td>
                          <td className="py-2 text-right">
                            {isPosted &&
                            canUnapply &&
                            a.allocation_kind === "apply" &&
                            !a.is_unapplied ? (
                              <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                className="min-h-[44px] sm:min-h-0"
                                onClick={() => {
                                  setUnapplyDate(todayIso());
                                  setUnapplyTarget(a);
                                }}
                              >
                                <RotateCcw className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                                Unapply
                              </Button>
                            ) : null}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </CardContent>
            </Card>
          ) : null}

          {receipt.events.length > 0 ? (
            <Card>
              <CardHeader>
                <CardTitle>Immutable Event &amp; Journal Ledger</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-border text-xs uppercase text-muted-foreground">
                      <tr>
                        <th className="py-2 pr-3">Seq</th>
                        <th className="py-2 pr-3">Event</th>
                        <th className="py-2 pr-3">Date</th>
                        <th className="py-2 pr-3 text-right">Advance Delta (2410)</th>
                        <th className="py-2 pr-3">Reason</th>
                        <th className="py-2">Journal</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {receipt.events.map((evt) => (
                        <tr key={evt.id}>
                          <td className="py-2 pr-3 font-mono text-xs">{evt.payment_sequence}</td>
                          <td className="py-2 pr-3 uppercase text-xs font-medium">
                            {evt.event_kind}
                          </td>
                          <td className="py-2 pr-3 font-mono text-xs">{evt.effective_date}</td>
                          <td className="py-2 pr-3 text-right font-mono tabular-nums">
                            {receipt.currency} {evt.advance_delta}
                          </td>
                          <td className="py-2 pr-3 text-xs text-muted-foreground">
                            {evt.reason ?? "—"}
                          </td>
                          <td className="py-2">
                            <Link
                              href={`/finance/journals/${evt.journal_entry_id}`}
                              className="text-xs font-medium text-primary underline"
                            >
                              View JE
                            </Link>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </CardContent>
            </Card>
          ) : null}

          {/* Post Modal */}
          <Modal open={postOpen} onClose={() => setPostOpen(false)} title="Post Customer Receipt">
            <form className="space-y-4" onSubmit={(e) => void handlePost(e)}>
              <p className="text-sm text-muted-foreground">
                Posts gross receipt <strong>{receipt.currency} {receipt.gross_amount}</strong>{" "}
                (Dr Cash/Bank, Cr 2410 Customer Advances) and applies any initial invoice splits
                atomically. A receipt number and bank movement claim are assigned permanently.
              </p>
              {hasPendingRemainder ? (
                <label className="flex items-start gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={confirmAdvance}
                    onChange={(e) => setConfirmAdvance(e.target.checked)}
                    className="mt-1 h-4 w-4"
                  />
                  <span>
                    I confirm{" "}
                    <strong>
                      {receipt.currency}{" "}
                      {formatCents(grossCents - pendingInitialTotalCents)}
                    </strong>{" "}
                    will remain unallocated in Customer Advances (2410).
                  </span>
                </label>
              ) : null}
              <div className="space-y-1">
                <Label htmlFor="postOv">Soft-closed period override reason (optional)</Label>
                <Input
                  id="postOv"
                  value={postOverride}
                  onChange={(e) => setPostOverride(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <div className="flex justify-end gap-2">
                <Button
                  type="button"
                  variant="outline"
                  className="min-h-[44px] sm:min-h-0"
                  onClick={() => setPostOpen(false)}
                >
                  Cancel
                </Button>
                <Button
                  type="submit"
                  className="min-h-[44px] sm:min-h-0"
                  disabled={
                    postMutation.isPending || (hasPendingRemainder && !confirmAdvance)
                  }
                >
                  {postMutation.isPending ? "Posting..." : "Confirm Post"}
                </Button>
              </div>
            </form>
          </Modal>

          {/* Reject Modal */}
          <Modal open={rejectOpen} onClose={() => setRejectOpen(false)} title="Reject Receipt">
            <form className="space-y-4" onSubmit={(e) => void handleReject(e)}>
              <div className="space-y-1">
                <Label htmlFor="rejReason">Reason (required)</Label>
                <Input
                  id="rejReason"
                  required
                  minLength={3}
                  value={rejectReason}
                  onChange={(e) => setRejectReason(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <div className="flex justify-end gap-2">
                <Button
                  type="button"
                  variant="outline"
                  className="min-h-[44px] sm:min-h-0"
                  onClick={() => setRejectOpen(false)}
                >
                  Cancel
                </Button>
                <Button
                  type="submit"
                  variant="danger"
                  className="min-h-[44px] sm:min-h-0"
                  disabled={rejectMutation.isPending}
                >
                  Return to Draft
                </Button>
              </div>
            </form>
          </Modal>

          {/* Cancel Modal */}
          <Modal
            open={cancelOpen}
            onClose={() => setCancelOpen(false)}
            title="Cancel Draft Receipt"
          >
            <div className="space-y-4">
              <p className="text-sm text-muted-foreground">
                Cancelling permanently closes this draft. No GL entry or bank movement claim was
                created.
              </p>
              <div className="flex justify-end gap-2">
                <Button
                  type="button"
                  variant="outline"
                  className="min-h-[44px] sm:min-h-0"
                  onClick={() => setCancelOpen(false)}
                >
                  Keep Draft
                </Button>
                <Button
                  type="button"
                  variant="danger"
                  className="min-h-[44px] sm:min-h-0"
                  disabled={cancelMutation.isPending}
                  onClick={() => void handleCancel()}
                >
                  Confirm Cancel
                </Button>
              </div>
            </div>
          </Modal>

          {/* Apply Available Advance Modal */}
          <Modal
            open={allocOpen}
            onClose={() => setAllocOpen(false)}
            title="Apply Available Customer Advance"
          >
            <form className="space-y-4" onSubmit={(e) => void handleAllocate(e)}>
              <p className="text-xs text-muted-foreground">
                Available advance:{" "}
                <strong className="font-mono">
                  {receipt.currency} {receipt.available_advance}
                </strong>
                . Posts Dr 2410 Customer Advances, Cr 1200 AR.
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="space-y-1">
                  <Label htmlFor="alDate">Allocation Date</Label>
                  <Input
                    id="alDate"
                    type="date"
                    required
                    value={allocDate}
                    onChange={(e) => setAllocDate(e.target.value)}
                    className="min-h-[44px] sm:min-h-0"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="alReason">Reason (optional)</Label>
                  <Input
                    id="alReason"
                    value={allocReason}
                    onChange={(e) => setAllocReason(e.target.value)}
                    className="min-h-[44px] sm:min-h-0"
                  />
                </div>
              </div>
              {openItemsQuery.isLoading ? (
                <Skeleton className="h-24 w-full" />
              ) : openItems.length === 0 ? (
                <p className="text-sm text-muted-foreground">No open invoices as of {allocDate}.</p>
              ) : (
                <div className="max-h-60 space-y-2 overflow-y-auto">
                  {openItems.map((inv) => (
                    <div
                      key={inv.invoice_id}
                      className="flex items-center justify-between gap-2 rounded border border-border p-2 text-xs"
                    >
                      <div>
                        <p className="font-mono font-medium">
                          {inv.invoice_number ?? inv.invoice_id.slice(0, 8)}
                        </p>
                        <p className="text-muted-foreground">
                          Open: {inv.currency} {inv.outstanding_amount}
                        </p>
                      </div>
                      <Input
                        inputMode="decimal"
                        placeholder="0.00"
                        value={allocAmounts[inv.invoice_id] ?? ""}
                        onChange={(e) =>
                          setAllocAmounts((prev) => ({
                            ...prev,
                            [inv.invoice_id]: e.target.value,
                          }))
                        }
                        className="w-28 text-right font-mono tabular-nums"
                      />
                    </div>
                  ))}
                </div>
              )}
              <div className="space-y-1">
                <Label htmlFor="alOv">Soft-closed override reason (optional)</Label>
                <Input
                  id="alOv"
                  value={allocOverride}
                  onChange={(e) => setAllocOverride(e.target.value)}
                />
              </div>
              {allocSummary.hasOverAllocation ? (
                <p role="alert" className="text-xs text-danger">
                  Allocation exceeds available advance.
                </p>
              ) : null}
              <div className="flex justify-end gap-2">
                <Button type="button" variant="outline" onClick={() => setAllocOpen(false)}>
                  Cancel
                </Button>
                <Button
                  type="submit"
                  disabled={
                    allocateMutation.isPending ||
                    selectedAllocs.length === 0 ||
                    allocSummary.hasOverAllocation ||
                    allocSummary.hasLineOverInvoice
                  }
                >
                  Apply {allocSummary.formattedAllocated}
                </Button>
              </div>
            </form>
          </Modal>

          {/* Full Unapply Modal */}
          <Modal
            open={Boolean(unapplyTarget)}
            onClose={() => setUnapplyTarget(null)}
            title="Full Unapply Allocation"
          >
            {unapplyTarget ? (
              <form className="space-y-4" onSubmit={(e) => void handleUnapply(e)}>
                <p className="text-sm text-muted-foreground">
                  Releases the <strong>entire</strong> allocation of{" "}
                  <strong className="font-mono">
                    {receipt.currency} {unapplyTarget.amount}
                  </strong>{" "}
                  back to Customer Advances (2410) (Dr 1200 AR, Cr 2410). Partial unapply is not
                  permitted; reallocate after unapplying if needed.
                </p>
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="space-y-1">
                    <Label htmlFor="unDate">Effective Date</Label>
                    <Input
                      id="unDate"
                      type="date"
                      required
                      value={unapplyDate}
                      onChange={(e) => setUnapplyDate(e.target.value)}
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="unReason">Reason (required)</Label>
                    <Input
                      id="unReason"
                      required
                      minLength={3}
                      value={unapplyReason}
                      onChange={(e) => setUnapplyReason(e.target.value)}
                    />
                  </div>
                </div>
                <div className="space-y-1">
                  <Label htmlFor="unOv">Soft-closed override reason (optional)</Label>
                  <Input
                    id="unOv"
                    value={unapplyOverride}
                    onChange={(e) => setUnapplyOverride(e.target.value)}
                  />
                </div>
                <div className="flex justify-end gap-2">
                  <Button type="button" variant="outline" onClick={() => setUnapplyTarget(null)}>
                    Cancel
                  </Button>
                  <Button type="submit" variant="danger" disabled={unapplyMutation.isPending}>
                    Confirm Full Unapply
                  </Button>
                </div>
              </form>
            ) : null}
          </Modal>

          {/* Reverse Receipt Modal */}
          <Modal
            open={reverseOpen}
            onClose={() => setReverseOpen(false)}
            title="Reverse Posted Receipt"
          >
            <form className="space-y-4" onSubmit={(e) => void handleReverse(e)}>
              <p className="text-sm text-muted-foreground">
                <strong>Reversal vs Unapplication:</strong> Unapplication releases one allocation
                back to Customer Advances while keeping the receipt posted. Reversal unwinds all
                active allocations newest-first (Dr 1200, Cr 2410) and reverses the gross receipt{" "}
                <strong className="font-mono">
                  {receipt.currency} {receipt.gross_amount}
                </strong>{" "}
                (Dr 2410, Cr Cash/Bank). The bank movement ID stays permanently claimed.
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="space-y-1">
                  <Label htmlFor="revDate">Reversal Date</Label>
                  <Input
                    id="revDate"
                    type="date"
                    required
                    value={reverseDate}
                    onChange={(e) => setReverseDate(e.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="revReason">Reason (required)</Label>
                  <Input
                    id="revReason"
                    required
                    minLength={3}
                    value={reverseReason}
                    onChange={(e) => setReverseReason(e.target.value)}
                  />
                </div>
              </div>
              <div className="space-y-1">
                <Label htmlFor="revOv">Soft-closed override reason (optional)</Label>
                <Input
                  id="revOv"
                  value={reverseOverride}
                  onChange={(e) => setReverseOverride(e.target.value)}
                />
              </div>
              <div className="flex justify-end gap-2">
                <Button type="button" variant="outline" onClick={() => setReverseOpen(false)}>
                  Cancel
                </Button>
                <Button type="submit" variant="danger" disabled={reverseMutation.isPending}>
                  Confirm Reversal
                </Button>
              </div>
            </form>
          </Modal>
        </>
      )}
    </div>
  );
}
