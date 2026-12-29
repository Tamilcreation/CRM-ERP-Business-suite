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
import { useEffect, useRef, useState, type FormEvent } from "react";

import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import {
  BANK_PAYMENT_METHODS,
  PaymentStatusBadge,
  paymentMethodLabel,
} from "@/components/finance/payments-helpers";
import {
  SUPPLIER_PAYMENTS_PERMS,
  SupplierPaymentsCaNotice,
  SupplierPaymentsFeedback,
  computeSupplierAllocationSummary,
  isSupplierPaymentVersionConflictError,
} from "@/components/finance/supplier-payments-helpers";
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
import { usePaymentAccounts } from "@/hooks/use-payments";
import {
  useAllocateSupplierPayment,
  useApOpenItems,
  useCancelSupplierPayment,
  usePostSupplierPayment,
  useRejectSupplierPayment,
  useReverseSupplierPayment,
  useSubmitSupplierPayment,
  useSupplierPayment,
  useUnapplySupplierPaymentAllocation,
  useUpdateSupplierPayment,
} from "@/hooks/use-supplier-payments";
import { toast } from "@/stores/toast-store";
import type { PaymentMethod } from "@/types/payments";
import type { SupplierPaymentAllocationRead } from "@/types/supplier-payments";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export default function SupplierPaymentDetailPage() {
  return (
    <FinanceRouteGuard
      permission={SUPPLIER_PAYMENTS_PERMS.READ}
      title="Supplier Payment Detail"
    >
      <SupplierPaymentDetailContent />
    </FinanceRouteGuard>
  );
}

function SupplierPaymentDetailContent() {
  const params = useParams<{ id: string }>();
  const paymentId = typeof params?.id === "string" ? params.id : "";
  const { hasPermission } = useAuth();

  const canUpdate = hasPermission(SUPPLIER_PAYMENTS_PERMS.UPDATE);
  const canSubmit = hasPermission(SUPPLIER_PAYMENTS_PERMS.SUBMIT);
  const canPost = hasPermission(SUPPLIER_PAYMENTS_PERMS.POST);
  const canAllocate = hasPermission(SUPPLIER_PAYMENTS_PERMS.ALLOCATE);
  const canUnapply = hasPermission(SUPPLIER_PAYMENTS_PERMS.UNAPPLY);
  const canReverse = hasPermission(SUPPLIER_PAYMENTS_PERMS.REVERSE);
  const canOverrideClosed = hasPermission("finance:periods:post_closed");
  const canReadJournals = hasPermission("finance:journals:read");

  const paymentQuery = useSupplierPayment(paymentId);
  const accountsQuery = usePaymentAccounts(true, canUpdate);
  const payment = paymentQuery.data;

  const updateMutation = useUpdateSupplierPayment();
  const submitMutation = useSubmitSupplierPayment();
  const rejectMutation = useRejectSupplierPayment();
  const cancelMutation = useCancelSupplierPayment();
  const postMutation = usePostSupplierPayment();
  const allocateMutation = useAllocateSupplierPayment();
  const unapplyMutation = useUnapplySupplierPaymentAllocation();
  const reverseMutation = useReverseSupplierPayment();

  const submitIntent = useIdempotencyIntent();
  const rejectIntent = useIdempotencyIntent();
  const cancelIntent = useIdempotencyIntent();
  const postIntent = useIdempotencyIntent();
  const allocIntent = useIdempotencyIntent();
  const unapplyIntent = useIdempotencyIntent();
  const reverseIntent = useIdempotencyIntent();
  const actionLockRef = useRef(false);

  const isDraft = payment?.status === "draft";
  const isSubmitted = payment?.status === "submitted";
  const isPosted = payment?.status === "posted";
  const isReversed = payment?.status === "reversed";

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
  const [postConfirmAdv, setPostConfirmAdv] = useState(true);
  const [postOverrideReason, setPostOverrideReason] = useState("");

  // Allocate modal
  const [allocOpen, setAllocOpen] = useState(false);
  const [allocDate, setAllocDate] = useState(todayIso());
  const [allocReason, setAllocReason] = useState("");
  const [allocOverrideReason, setAllocOverrideReason] = useState("");
  const [allocInputs, setAllocInputs] = useState<Record<string, string>>({});

  // Full unapply modal (no partial unapply supported)
  const [unapplyTarget, setUnapplyTarget] =
    useState<SupplierPaymentAllocationRead | null>(null);
  const [unapplyDate, setUnapplyDate] = useState(todayIso());
  const [unapplyReason, setUnapplyReason] = useState("");
  const [unapplyOverrideReason, setUnapplyOverrideReason] = useState("");

  // Reverse modal
  const [reverseOpen, setReverseOpen] = useState(false);
  const [reverseDate, setReverseDate] = useState(todayIso());
  const [reverseReason, setReverseReason] = useState("");
  const [reverseOverrideReason, setReverseOverrideReason] = useState("");

  const openItemsQuery = useApOpenItems(
    allocDate,
    payment?.supplier_id ?? "",
    false,
    Boolean(allocOpen && payment?.supplier_id && allocDate)
  );

  function hydrateDraft(p: NonNullable<typeof payment>) {
    setLoadedVersion(p.version);
    setEditDate(p.effective_date);
    setEditGross(p.gross_amount);
    setEditMethod(p.method as PaymentMethod);
    setEditPayAcctId(p.payment_account_id);
    setEditCanonTx(p.canonical_transaction_id ?? "");
    setEditVoucher(p.cash_voucher_no ?? "");
    setEditRawRef(p.raw_reference ?? "");
    setEditEvidence(p.evidence_ref ?? "");
    setEditMemo(p.memo ?? "");
  }

  useEffect(() => {
    if (payment && loadedVersion === null) {
      hydrateDraft(payment);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [payment, loadedVersion]);

  async function handleReloadLatest() {
    setActionError(null);
    const refreshed = await paymentQuery.refetch();
    if (refreshed.data) {
      // Mandatory Amendment #1: reset stale edit state ONLY when reloading stale 409
      hydrateDraft(refreshed.data);
      submitIntent.resetKey();
      rejectIntent.resetKey();
      cancelIntent.resetKey();
      postIntent.resetKey();
      allocIntent.resetKey();
      unapplyIntent.resetKey();
      reverseIntent.resetKey();
      toast({ title: "Reloaded latest supplier payment.", variant: "default" });
    }
  }

  function handleActionError(err: unknown) {
    setActionError(err);
    // Do NOT wipe user inputs on business-rule conflicts!
    if (isSupplierPaymentVersionConflictError(err)) {
      setLoadedVersion(null);
    }
  }

  async function handleSaveDraft(e: FormEvent) {
    e.preventDefault();
    if (!payment || actionLockRef.current || updateMutation.isPending) return;
    actionLockRef.current = true;
    setActionError(null);
    const isBank = BANK_PAYMENT_METHODS.has(editMethod);
    try {
      const updated = await updateMutation.mutateAsync({
        paymentId: payment.id,
        payload: {
          expected_version: payment.version,
          payment_account_id: editPayAcctId || undefined,
          effective_date: editDate,
          method: editMethod,
          gross_amount: editGross.trim(),
          canonical_transaction_id: isBank ? editCanonTx.trim() || null : null,
          cash_voucher_no: !isBank ? editVoucher.trim() || null : null,
          raw_reference: editRawRef.trim() || null,
          evidence_ref: editEvidence.trim() || null,
          memo: editMemo.trim() || null,
        },
      });
      hydrateDraft(updated);
      toast({ title: "Draft updated.", variant: "success" });
    } catch (err) {
      handleActionError(err);
    } finally {
      actionLockRef.current = false;
    }
  }

  async function handleSubmitForReview() {
    if (!payment || actionLockRef.current || submitMutation.isPending) return;
    actionLockRef.current = true;
    setActionError(null);
    try {
      const updated = await submitIntent.runOnce((key) =>
        submitMutation.mutateAsync({
          paymentId: payment.id,
          payload: { expected_version: payment.version },
          idempotencyKey: key,
        })
      );
      if (updated) {
        hydrateDraft(updated);
        toast({ title: "Submitted for independent review.", variant: "success" });
      }
    } catch (err) {
      handleActionError(err);
    } finally {
      actionLockRef.current = false;
    }
  }

  async function handleReject(e: FormEvent) {
    e.preventDefault();
    if (!payment || !rejectReason.trim() || actionLockRef.current) return;
    actionLockRef.current = true;
    setActionError(null);
    try {
      const updated = await rejectIntent.runOnce((key) =>
        rejectMutation.mutateAsync({
          paymentId: payment.id,
          payload: {
            expected_version: payment.version,
            reason: rejectReason.trim(),
          },
          idempotencyKey: key,
        })
      );
      if (updated) {
        setRejectOpen(false);
        setRejectReason("");
        hydrateDraft(updated);
        toast({ title: "Returned to draft.", variant: "default" });
      }
    } catch (err) {
      handleActionError(err);
    } finally {
      actionLockRef.current = false;
    }
  }

  async function handleCancel() {
    if (!payment || actionLockRef.current) return;
    actionLockRef.current = true;
    setActionError(null);
    try {
      const updated = await cancelIntent.runOnce((key) =>
        cancelMutation.mutateAsync({
          paymentId: payment.id,
          payload: { expected_version: payment.version },
          idempotencyKey: key,
        })
      );
      if (updated) {
        setCancelOpen(false);
        hydrateDraft(updated);
        toast({ title: "Draft cancelled.", variant: "default" });
      }
    } catch (err) {
      handleActionError(err);
    } finally {
      actionLockRef.current = false;
    }
  }

  async function handlePost(e: FormEvent) {
    e.preventDefault();
    if (!payment || actionLockRef.current || postMutation.isPending) return;
    actionLockRef.current = true;
    setActionError(null);
    try {
      const updated = await postIntent.runOnce((key) =>
        postMutation.mutateAsync({
          paymentId: payment.id,
          payload: {
            expected_version: payment.version,
            confirm_unallocated_advance: postConfirmAdv,
            closed_period_override_reason: postOverrideReason.trim() || null,
          },
          idempotencyKey: key,
        })
      );
      if (updated) {
        setPostOpen(false);
        setPostOverrideReason("");
        hydrateDraft(updated);
        toast({
          title: `Posted ${updated.payment_number ?? "supplier payment"}.`,
          variant: "success",
        });
      }
    } catch (err) {
      handleActionError(err);
    } finally {
      actionLockRef.current = false;
    }
  }

  async function handleAllocate(e: FormEvent) {
    e.preventDefault();
    if (!payment || actionLockRef.current || allocateMutation.isPending) return;
    const rows = (openItemsQuery.data?.items ?? [])
      .filter((item) => (allocInputs[item.bill_id] ?? "").trim() !== "")
      .map((item) => ({
        bill_id: item.bill_id,
        amount: (allocInputs[item.bill_id] ?? "").trim(),
        maxAmount: item.outstanding_amount,
        expected_settlement_version: item.settlement_version,
      }));
    if (rows.length === 0) return;
    const sum = computeSupplierAllocationSummary(payment.available_advance, rows);
    if (sum.hasInvalid || sum.hasOverAllocation || sum.hasLineOverBill) return;

    actionLockRef.current = true;
    setActionError(null);
    try {
      const updated = await allocIntent.runOnce((key) =>
        allocateMutation.mutateAsync({
          paymentId: payment.id,
          payload: {
            expected_version: payment.version,
            effective_date: allocDate,
            allocations: rows.map((r) => ({
              bill_id: r.bill_id,
              amount: r.amount,
              expected_settlement_version: r.expected_settlement_version,
            })),
            reason: allocReason.trim() || null,
            closed_period_override_reason: allocOverrideReason.trim() || null,
          },
          idempotencyKey: key,
        })
      );
      if (updated) {
        setAllocOpen(false);
        setAllocInputs({});
        setAllocReason("");
        setAllocOverrideReason("");
        hydrateDraft(updated);
        toast({ title: "Advance allocated to bill(s).", variant: "success" });
      }
    } catch (err) {
      handleActionError(err);
    } finally {
      actionLockRef.current = false;
    }
  }

  async function handleUnapply(e: FormEvent) {
    e.preventDefault();
    if (!payment || !unapplyTarget || !unapplyReason.trim() || actionLockRef.current)
      return;
    actionLockRef.current = true;
    setActionError(null);
    try {
      const updated = await unapplyIntent.runOnce((key) =>
        unapplyMutation.mutateAsync({
          paymentId: payment.id,
          allocationId: unapplyTarget.id,
          payload: {
            expected_version: payment.version,
            effective_date: unapplyDate,
            reason: unapplyReason.trim(),
            closed_period_override_reason: unapplyOverrideReason.trim() || null,
          },
          idempotencyKey: key,
        })
      );
      if (updated) {
        setUnapplyTarget(null);
        setUnapplyReason("");
        setUnapplyOverrideReason("");
        hydrateDraft(updated);
        toast({
          title: "Allocation fully unapplied back to Supplier Advance (1410).",
          variant: "success",
        });
      }
    } catch (err) {
      handleActionError(err);
    } finally {
      actionLockRef.current = false;
    }
  }

  async function handleReverse(e: FormEvent) {
    e.preventDefault();
    if (!payment || !reverseReason.trim() || actionLockRef.current) return;
    actionLockRef.current = true;
    setActionError(null);
    try {
      const updated = await reverseIntent.runOnce((key) =>
        reverseMutation.mutateAsync({
          paymentId: payment.id,
          payload: {
            expected_version: payment.version,
            effective_date: reverseDate,
            reason: reverseReason.trim(),
            closed_period_override_reason: reverseOverrideReason.trim() || null,
          },
          idempotencyKey: key,
        })
      );
      if (updated) {
        setReverseOpen(false);
        setReverseReason("");
        setReverseOverrideReason("");
        hydrateDraft(updated);
        toast({ title: "Supplier payment reversed.", variant: "default" });
      }
    } catch (err) {
      handleActionError(err);
    } finally {
      actionLockRef.current = false;
    }
  }

  if (paymentQuery.isLoading) {
    return <Skeleton className="h-72 w-full" />;
  }
  if (paymentQuery.isError || !payment) {
    return (
      <ErrorState
        message="Could not load supplier payment."
        onRetry={() => void paymentQuery.refetch()}
      />
    );
  }

  const openItems = openItemsQuery.data?.items ?? [];
  const modalAllocRows = openItems
    .filter((item) => (allocInputs[item.bill_id] ?? "").trim() !== "")
    .map((item) => ({
      bill_id: item.bill_id,
      amount: (allocInputs[item.bill_id] ?? "").trim(),
      maxAmount: item.outstanding_amount,
    }));
  const modalSummary = computeSupplierAllocationSummary(
    payment.available_advance,
    modalAllocRows
  );
  const canAllocateMore =
    isPosted && canAllocate && payment.available_advance !== "0.00";
  const activeAccounts = accountsQuery.data?.items ?? [];

  return (
    <div className="min-w-0 space-y-6">
      <Breadcrumbs
        items={[
          { label: "Finance", href: "/finance" },
          { label: "Supplier Payments", href: "/finance/supplier-payments" },
          { label: payment.payment_number ?? "Draft" },
        ]}
      />

      <PageHeader
        title={payment.payment_number ?? "Supplier Payment Draft"}
        description={`Effective ${payment.effective_date} · ${paymentMethodLabel(payment.method)} · Version ${payment.version}`}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <PaymentStatusBadge status={payment.status} />
            {isDraft && canSubmit ? (
              <Button
                type="button"
                disabled={submitMutation.isPending}
                className="min-h-[44px] sm:min-h-0"
                onClick={() => void handleSubmitForReview()}
              >
                <Send className="mr-1.5 h-4 w-4" aria-hidden="true" />
                Submit
              </Button>
            ) : null}
            {isDraft && canUpdate ? (
              <Button
                type="button"
                variant="outline"
                className="min-h-[44px] sm:min-h-0"
                onClick={() => {
                  cancelIntent.resetKey();
                  setCancelOpen(true);
                }}
              >
                <XCircle className="mr-1.5 h-4 w-4" aria-hidden="true" />
                Cancel Draft
              </Button>
            ) : null}
            {isSubmitted && canPost ? (
              <>
                <Button
                  type="button"
                  className="min-h-[44px] sm:min-h-0"
                  onClick={() => {
                    postIntent.resetKey();
                    setPostOpen(true);
                  }}
                >
                  <CheckCircle2 className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  Post Payment
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  className="min-h-[44px] sm:min-h-0"
                  onClick={() => {
                    rejectIntent.resetKey();
                    setRejectOpen(true);
                  }}
                >
                  <Ban className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  Reject
                </Button>
              </>
            ) : null}
            {canAllocateMore ? (
              <Button
                type="button"
                className="min-h-[44px] sm:min-h-0"
                onClick={() => {
                  allocIntent.resetKey();
                  setAllocDate(todayIso());
                  setAllocOpen(true);
                }}
              >
                <Plus className="mr-1.5 h-4 w-4" aria-hidden="true" />
                Allocate Advance
              </Button>
            ) : null}
            {isPosted && canReverse ? (
              <Button
                type="button"
                variant="destructive"
                className="min-h-[44px] sm:min-h-0"
                onClick={() => {
                  reverseIntent.resetKey();
                  setReverseDate(todayIso());
                  setReverseOpen(true);
                }}
              >
                <RotateCcw className="mr-1.5 h-4 w-4" aria-hidden="true" />
                Reverse Payment
              </Button>
            ) : null}
          </div>
        }
      />

      <SupplierPaymentsCaNotice />
      <SupplierPaymentsFeedback
        error={actionError}
        fallback="Supplier payment action failed."
        onReload={() => void handleReloadLatest()}
      />

      {payment.rejection_reason && isDraft ? (
        <div
          role="note"
          className="rounded-lg border border-warning/40 bg-warning/10 px-3.5 py-2.5 text-sm"
        >
          <strong>Last rejection reason:</strong> {payment.rejection_reason}
        </div>
      ) : null}

      {/* Authoritative summary cards */}
      <div className="grid gap-3 sm:grid-cols-3">
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-muted-foreground">Gross Amount</p>
            <p className="mt-1 font-mono text-lg font-semibold tabular-nums">
              {payment.currency} {payment.gross_amount}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-muted-foreground">Allocated to Bills</p>
            <p className="mt-1 font-mono text-lg font-semibold tabular-nums">
              {payment.currency} {payment.allocated_amount}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-muted-foreground">
              Available Supplier Advance (1410)
            </p>
            <p className="mt-1 font-mono text-lg font-semibold tabular-nums">
              {payment.currency} {payment.available_advance}
            </p>
          </CardContent>
        </Card>
      </div>

      {/* Draft edit form vs immutable posted view */}
      {isDraft && canUpdate ? (
        <Card>
          <CardHeader>
            <CardTitle>Edit Draft (Version {payment.version})</CardTitle>
          </CardHeader>
          <CardContent>
            <form
              className="grid gap-4 md:grid-cols-2"
              onSubmit={(e) => void handleSaveDraft(e)}
            >
              <div className="space-y-1.5">
                <Label htmlFor="editPayAcct">Payment Account</Label>
                <Select
                  id="editPayAcct"
                  value={editPayAcctId}
                  onChange={(e) => setEditPayAcctId(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                >
                  {activeAccounts.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.code} — {a.name}
                    </option>
                  ))}
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="editDate">Effective Date</Label>
                <Input
                  id="editDate"
                  type="date"
                  value={editDate}
                  onChange={(e) => setEditDate(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="editGross">Gross Amount ({payment.currency})</Label>
                <Input
                  id="editGross"
                  inputMode="decimal"
                  value={editGross}
                  onChange={(e) => setEditGross(e.target.value)}
                  className="min-h-[44px] font-mono tabular-nums sm:min-h-0"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="editMethod">Method</Label>
                <Select
                  id="editMethod"
                  value={editMethod}
                  onChange={(e) => setEditMethod(e.target.value as PaymentMethod)}
                  className="min-h-[44px] sm:min-h-0"
                >
                  <option value="bank_transfer">Bank Transfer</option>
                  <option value="upi">UPI</option>
                  <option value="card">Card</option>
                  <option value="cheque">Cheque</option>
                  <option value="cash">Cash</option>
                </Select>
              </div>
              {BANK_PAYMENT_METHODS.has(editMethod) ? (
                <div className="space-y-1.5">
                  <Label htmlFor="editCanon">Canonical Bank UTR</Label>
                  <Input
                    id="editCanon"
                    value={editCanonTx}
                    onChange={(e) => setEditCanonTx(e.target.value)}
                    className="min-h-[44px] font-mono sm:min-h-0"
                  />
                </div>
              ) : (
                <div className="space-y-1.5">
                  <Label htmlFor="editVoucher">Cash Voucher #</Label>
                  <Input
                    id="editVoucher"
                    value={editVoucher}
                    onChange={(e) => setEditVoucher(e.target.value)}
                    className="min-h-[44px] font-mono sm:min-h-0"
                  />
                </div>
              )}
              <div className="space-y-1.5">
                <Label htmlFor="editRef">External Reference</Label>
                <Input
                  id="editRef"
                  value={editRawRef}
                  onChange={(e) => setEditRawRef(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="editEvidence">Evidence Ref</Label>
                <Input
                  id="editEvidence"
                  value={editEvidence}
                  onChange={(e) => setEditEvidence(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="editMemo">Memo</Label>
                <Input
                  id="editMemo"
                  value={editMemo}
                  onChange={(e) => setEditMemo(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <div className="flex justify-end md:col-span-2">
                <Button
                  type="submit"
                  disabled={updateMutation.isPending}
                  className="min-h-[44px] sm:min-h-0"
                >
                  <Save className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  {updateMutation.isPending ? "Saving..." : "Save Changes"}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardHeader className="flex flex-row items-center justify-between">
            <CardTitle className="flex items-center gap-2">
              <Lock className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
              {isPosted || isReversed
                ? "Immutable Payment Snapshot"
                : "Payment Summary"}
            </CardTitle>
            {isReversed ? <Badge variant="danger">REVERSED</Badge> : null}
          </CardHeader>
          <CardContent className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <p className="text-xs text-muted-foreground">Reference / UTR</p>
              <p className="font-mono text-xs">
                {payment.canonical_transaction_id ??
                  payment.cash_voucher_no ??
                  payment.raw_reference ??
                  "—"}
              </p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Method</p>
              <p>{paymentMethodLabel(payment.method)}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Evidence</p>
              <p className="font-mono text-xs">{payment.evidence_ref ?? "—"}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Memo</p>
              <p>{payment.memo ?? "—"}</p>
            </div>
            {payment.reversal_reason ? (
              <div className="sm:col-span-2 lg:col-span-4 rounded-lg border border-danger/30 bg-danger/5 p-2.5 text-xs">
                <strong>Reversed on {payment.reversal_date}:</strong>{" "}
                {payment.reversal_reason}
              </div>
            ) : null}
          </CardContent>
        </Card>
      )}

      {/* Allocation History */}
      <Card>
        <CardHeader>
          <CardTitle>Allocation History</CardTitle>
        </CardHeader>
        <CardContent>
          {payment.allocations.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              No bill allocations recorded yet.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-border text-xs uppercase text-muted-foreground">
                  <tr>
                    <th className="py-2 pr-3">Kind</th>
                    <th className="py-2 pr-3">Bill</th>
                    <th className="py-2 pr-3">Date</th>
                    <th className="py-2 pr-3 text-right">Amount</th>
                    <th className="py-2 pr-3">Journal</th>
                    <th className="py-2 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {payment.allocations.map((alloc) => (
                    <tr key={alloc.id}>
                      <td className="py-2 pr-3">
                        <Badge
                          variant={
                            alloc.allocation_kind === "apply"
                              ? alloc.is_unapplied
                                ? "secondary"
                                : "success"
                              : "warning"
                          }
                        >
                          {alloc.allocation_kind.toUpperCase()}
                          {alloc.allocation_kind === "apply" && alloc.is_unapplied
                            ? " (UNAPPLIED)"
                            : ""}
                        </Badge>
                      </td>
                      <td className="py-2 pr-3 font-mono text-xs">
                        <Link
                          href={`/finance/bills/${alloc.bill_id}`}
                          className="text-primary underline-offset-2 hover:underline"
                        >
                          {alloc.bill_id.slice(0, 8)}…
                        </Link>
                      </td>
                      <td className="py-2 pr-3 font-mono text-xs">
                        {alloc.effective_date}
                      </td>
                      <td className="py-2 pr-3 text-right font-mono tabular-nums">
                        {payment.currency} {alloc.amount}
                      </td>
                      <td className="py-2 pr-3 font-mono text-xs">
                        {canReadJournals ? (
                          <Link
                            href={`/finance/journals/${alloc.journal_entry_id}`}
                            className="text-primary underline-offset-2 hover:underline"
                          >
                            {alloc.journal_entry_id.slice(0, 8)}…
                          </Link>
                        ) : (
                          `${alloc.journal_entry_id.slice(0, 8)}…`
                        )}
                      </td>
                      <td className="py-2 text-right">
                        {isPosted &&
                        canUnapply &&
                        alloc.allocation_kind === "apply" &&
                        !alloc.is_unapplied ? (
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            className="min-h-[44px] sm:min-h-0"
                            onClick={() => {
                              unapplyIntent.resetKey();
                              setUnapplyDate(todayIso());
                              setUnapplyReason("");
                              setUnapplyTarget(alloc);
                            }}
                          >
                            <Undo2 className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                            Full Unapply
                          </Button>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Immutable Event Ledger */}
      <Card>
        <CardHeader>
          <CardTitle>Event &amp; Journal History</CardTitle>
        </CardHeader>
        <CardContent>
          {payment.events.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              No posted accounting events yet.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-border text-xs uppercase text-muted-foreground">
                  <tr>
                    <th className="py-2 pr-3">Seq</th>
                    <th className="py-2 pr-3">Event</th>
                    <th className="py-2 pr-3">Date</th>
                    <th className="py-2 pr-3 text-right">Advance Δ</th>
                    <th className="py-2 pr-3">Reason</th>
                    <th className="py-2">Journal</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {payment.events.map((ev) => (
                    <tr key={ev.id}>
                      <td className="py-2 pr-3 font-mono text-xs">
                        {ev.payment_sequence}.{ev.batch_ordinal}
                      </td>
                      <td className="py-2 pr-3 uppercase text-xs font-medium">
                        {ev.event_kind}
                      </td>
                      <td className="py-2 pr-3 font-mono text-xs">
                        {ev.effective_date}
                      </td>
                      <td className="py-2 pr-3 text-right font-mono tabular-nums">
                        {ev.advance_delta}
                      </td>
                      <td className="py-2 pr-3 text-xs">{ev.reason ?? "—"}</td>
                      <td className="py-2 font-mono text-xs">
                        {canReadJournals ? (
                          <Link
                            href={`/finance/journals/${ev.journal_entry_id}`}
                            className="text-primary underline-offset-2 hover:underline"
                          >
                            {ev.journal_entry_id.slice(0, 8)}…
                          </Link>
                        ) : (
                          `${ev.journal_entry_id.slice(0, 8)}…`
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Reject Modal */}
      <Modal
        open={rejectOpen}
        onClose={() => setRejectOpen(false)}
        title="Reject Submitted Payment"
      >
        <form className="space-y-4" onSubmit={(e) => void handleReject(e)}>
          <div className="space-y-1.5">
            <Label htmlFor="spRejectReason">Reason (required)</Label>
            <Input
              id="spRejectReason"
              required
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
              variant="destructive"
              disabled={rejectMutation.isPending || !rejectReason.trim()}
              className="min-h-[44px] sm:min-h-0"
            >
              Reject to Draft
            </Button>
          </div>
        </form>
      </Modal>

      {/* Cancel Draft Modal */}
      <Modal
        open={cancelOpen}
        onClose={() => setCancelOpen(false)}
        title="Cancel Draft Supplier Payment"
      >
        <div className="space-y-4 text-sm">
          <p>This permanently marks the unposted draft as cancelled.</p>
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
              variant="destructive"
              disabled={cancelMutation.isPending}
              className="min-h-[44px] sm:min-h-0"
              onClick={() => void handleCancel()}
            >
              Confirm Cancel
            </Button>
          </div>
        </div>
      </Modal>

      {/* Post Modal */}
      <Modal
        open={postOpen}
        onClose={() => setPostOpen(false)}
        title="Post Supplier Payment"
      >
        <form className="space-y-4" onSubmit={(e) => void handlePost(e)}>
          <p className="text-sm text-muted-foreground">
            Posts <strong>Dr 1410 Supplier Advances / Cr Cash or Bank</strong> for{" "}
            <span className="font-mono">
              {payment.currency} {payment.gross_amount}
            </span>
            , then applies any pending initial allocations (
            <strong>Dr 2100 AP / Cr 1410</strong>).
          </p>
          <label className="flex items-start gap-2 text-sm">
            <input
              type="checkbox"
              className="mt-1 h-4 w-4"
              checked={postConfirmAdv}
              onChange={(e) => setPostConfirmAdv(e.target.checked)}
            />
            <span>
              Confirm holding any unallocated remainder as Supplier Advance (1410).
            </span>
          </label>
          {canOverrideClosed ? (
            <div className="space-y-1.5">
              <Label htmlFor="spPostOverride">
                Soft-closed period override reason (optional)
              </Label>
              <Input
                id="spPostOverride"
                value={postOverrideReason}
                onChange={(e) => setPostOverrideReason(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
          ) : null}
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
              disabled={postMutation.isPending}
              className="min-h-[44px] sm:min-h-0"
            >
              {postMutation.isPending ? "Posting..." : "Confirm Post"}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Allocate Modal */}
      <Modal
        open={allocOpen}
        onClose={() => setAllocOpen(false)}
        title="Allocate Available Supplier Advance"
      >
        <form className="space-y-4" onSubmit={(e) => void handleAllocate(e)}>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1">
              <Label htmlFor="spAllocDate">Effective Date</Label>
              <Input
                id="spAllocDate"
                type="date"
                required
                value={allocDate}
                onChange={(e) => setAllocDate(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="spAllocReason">Reason (optional)</Label>
              <Input
                id="spAllocReason"
                value={allocReason}
                onChange={(e) => setAllocReason(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
          </div>

          <p className="text-xs text-muted-foreground">
            Available advance:{" "}
            <span className="font-mono font-semibold">
              {payment.currency} {payment.available_advance}
            </span>
            . Open bill balances are loaded directly from the server.
          </p>

          {openItemsQuery.isLoading ? (
            <Skeleton className="h-24 w-full" />
          ) : openItems.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              No eligible open AP bills for this supplier as of {allocDate}.
            </p>
          ) : (
            <div className="max-h-64 overflow-y-auto rounded-lg border border-border">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border bg-surface-subtle uppercase text-muted-foreground">
                  <tr>
                    <th className="p-2">Bill</th>
                    <th className="p-2 text-right">Open</th>
                    <th className="p-2 text-right">Apply</th>
                    <th className="p-2" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {openItems.map((item) => (
                    <tr key={item.bill_id}>
                      <td className="p-2 font-mono">
                        {item.bill_number ?? item.supplier_invoice_number}
                      </td>
                      <td className="p-2 text-right font-mono tabular-nums">
                        {item.outstanding_amount}
                      </td>
                      <td className="p-2 text-right">
                        <Input
                          aria-label={`Allocate to ${item.bill_number ?? item.supplier_invoice_number}`}
                          inputMode="decimal"
                          placeholder="0.00"
                          value={allocInputs[item.bill_id] ?? ""}
                          onChange={(e) =>
                            setAllocInputs((prev) => ({
                              ...prev,
                              [item.bill_id]: e.target.value,
                            }))
                          }
                          className="ml-auto min-h-[44px] w-24 text-right font-mono sm:min-h-0"
                        />
                      </td>
                      <td className="p-2 text-right">
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          className="min-h-[44px] sm:min-h-0"
                          onClick={() =>
                            setAllocInputs((prev) => ({
                              ...prev,
                              [item.bill_id]: item.outstanding_amount,
                            }))
                          }
                        >
                          Max
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {canOverrideClosed ? (
            <div className="space-y-1">
              <Label htmlFor="spAllocOverride">
                Soft-closed override reason (optional)
              </Label>
              <Input
                id="spAllocOverride"
                value={allocOverrideReason}
                onChange={(e) => setAllocOverrideReason(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
          ) : null}

          <div className="flex flex-wrap justify-between gap-2 text-xs">
            <span>
              Allocating:{" "}
              <strong className="font-mono">
                {payment.currency} {modalSummary.formattedAllocated}
              </strong>
            </span>
            <span>
              Remaining advance:{" "}
              <strong className="font-mono">
                {modalSummary.formattedAdvance !== null
                  ? `${payment.currency} ${modalSummary.formattedAdvance}`
                  : "Exceeds advance"}
              </strong>
            </span>
          </div>

          <div className="flex justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              className="min-h-[44px] sm:min-h-0"
              onClick={() => setAllocOpen(false)}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={
                allocateMutation.isPending ||
                modalAllocRows.length === 0 ||
                modalSummary.hasOverAllocation ||
                modalSummary.hasLineOverBill
              }
              className="min-h-[44px] sm:min-h-0"
            >
              Apply Allocation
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
              Unapplies the <strong>entire</strong> allocation of{" "}
              <span className="font-mono">
                {payment.currency} {unapplyTarget.amount}
              </span>{" "}
              (<strong>Dr 1410 Supplier Advances / Cr 2100 AP</strong>). Partial
              unapplication is not supported.
            </p>
            <div className="space-y-1">
              <Label htmlFor="spUnapplyDate">Effective Date</Label>
              <Input
                id="spUnapplyDate"
                type="date"
                required
                value={unapplyDate}
                onChange={(e) => setUnapplyDate(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="spUnapplyReason">Reason (required)</Label>
              <Input
                id="spUnapplyReason"
                required
                value={unapplyReason}
                onChange={(e) => setUnapplyReason(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
            {canOverrideClosed ? (
              <div className="space-y-1">
                <Label htmlFor="spUnapplyOverride">
                  Soft-closed override reason (optional)
                </Label>
                <Input
                  id="spUnapplyOverride"
                  value={unapplyOverrideReason}
                  onChange={(e) => setUnapplyOverrideReason(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
            ) : null}
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                className="min-h-[44px] sm:min-h-0"
                onClick={() => setUnapplyTarget(null)}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                variant="destructive"
                disabled={unapplyMutation.isPending || !unapplyReason.trim()}
                className="min-h-[44px] sm:min-h-0"
              >
                Confirm Full Unapply
              </Button>
            </div>
          </form>
        ) : null}
      </Modal>

      {/* Reverse Modal */}
      <Modal
        open={reverseOpen}
        onClose={() => setReverseOpen(false)}
        title="Reverse Supplier Payment"
      >
        <form className="space-y-4" onSubmit={(e) => void handleReverse(e)}>
          <p className="text-sm text-muted-foreground">
            Unwinds all active allocations newest-first, then reverses the gross
            disbursement (<strong>Dr Cash or Bank / Cr 1410 Supplier Advances</strong>).
            The bank UTR remains permanently claimed.
          </p>
          <div className="space-y-1">
            <Label htmlFor="spRevDate">Reversal Date</Label>
            <Input
              id="spRevDate"
              type="date"
              required
              value={reverseDate}
              onChange={(e) => setReverseDate(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="spRevReason">Reason (required)</Label>
            <Input
              id="spRevReason"
              required
              value={reverseReason}
              onChange={(e) => setReverseReason(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            />
          </div>
          {canOverrideClosed ? (
            <div className="space-y-1">
              <Label htmlFor="spRevOverride">
                Soft-closed override reason (optional)
              </Label>
              <Input
                id="spRevOverride"
                value={reverseOverrideReason}
                onChange={(e) => setReverseOverrideReason(e.target.value)}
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
              variant="destructive"
              disabled={reverseMutation.isPending || !reverseReason.trim()}
              className="min-h-[44px] sm:min-h-0"
            >
              Confirm Reversal
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
