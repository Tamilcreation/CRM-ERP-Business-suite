"use client";

import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Lock,
  Pencil,
  Plus,
  RotateCcw,
  Send,
  Trash2,
  XCircle,
} from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { canReadCrmOwners } from "@/components/crm/work-display";
import { PageHeader } from "@/components/layout/page-header";
import { DocumentLineModal } from "@/components/sales/document-line-modal";
import {
  SALES_PERMS,
  SalesFeedback,
  SalesStatusBadge,
  formatMoney,
  useIdempotencyIntent,
} from "@/components/sales/sales-helpers";
import { SalesRouteGuard } from "@/components/sales/sales-route-guard";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { DateInput } from "@/components/ui/date-input";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import { useCrmOwners } from "@/hooks/use-crm";
import {
  useAcceptQuotation,
  useAddQuotationLine,
  useCancelQuotation,
  useConvertQuotationToOrder,
  useDeleteQuotation,
  useDeleteQuotationLine,
  useQuotation,
  useRejectQuotation,
  useReviseQuotation,
  useSendQuotation,
  useUpdateQuotation,
  useUpdateQuotationLine,
} from "@/hooks/use-sales";
import { parseSalesApiError } from "@/services/sales";
import { toast } from "@/stores/toast-store";
import { SALES_LIMITS, type QuotationLine } from "@/types/sales";

function QuotationDetailContent() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const quotationId = typeof params?.id === "string" ? params.id : "";
  const { hasPermission } = useAuth();

  const canUpdate = hasPermission(SALES_PERMS.QUOTATIONS_UPDATE);
  const canSend = hasPermission(SALES_PERMS.QUOTATIONS_SEND);
  const canAccept = hasPermission(SALES_PERMS.QUOTATIONS_ACCEPT);
  const canReject = hasPermission(SALES_PERMS.QUOTATIONS_REJECT);
  const canDelete = hasPermission(SALES_PERMS.QUOTATIONS_DELETE);
  const canReadQuotations =
    hasPermission(SALES_PERMS.QUOTATIONS_READ) ||
    hasPermission(SALES_PERMS.QUOTATIONS_READ_ALL);
  const canConvertToOrder =
    canReadQuotations && hasPermission(SALES_PERMS.ORDERS_CREATE);
  const canAssignOrderOwner = hasPermission(SALES_PERMS.ORDERS_ASSIGN);
  const canListOrderOwners = canAssignOrderOwner && canReadCrmOwners(hasPermission);

  const quotationQuery = useQuotation(quotationId, Boolean(quotationId));
  const quotation = quotationQuery.data;

  const updateQuotation = useUpdateQuotation(quotationId);
  const addLine = useAddQuotationLine(quotationId);
  const updateLine = useUpdateQuotationLine(quotationId);
  const deleteLine = useDeleteQuotationLine(quotationId);
  const sendMutation = useSendQuotation(quotationId);
  const acceptMutation = useAcceptQuotation(quotationId);
  const rejectMutation = useRejectQuotation(quotationId);
  const reviseMutation = useReviseQuotation(quotationId);
  const cancelMutation = useCancelQuotation(quotationId);
  const deleteMutation = useDeleteQuotation();
  const convertMutation = useConvertQuotationToOrder(quotationId);
  const ownersQuery = useCrmOwners(canListOrderOwners);

  const acceptKey = useIdempotencyIntent();
  const convertKey = useIdempotencyIntent();

  const [actionError, setActionError] = useState<unknown>(null);
  const [lineModalOpen, setLineModalOpen] = useState(false);
  const [editingLine, setEditingLine] = useState<QuotationLine | null>(null);
  const [removeLineTarget, setRemoveLineTarget] = useState<QuotationLine | null>(null);

  const [rejectOpen, setRejectOpen] = useState(false);
  const [rejectionReason, setRejectionReason] = useState("");
  const [reviseOpen, setReviseOpen] = useState(false);
  const [reviseValidUntil, setReviseValidUntil] = useState("");
  const [reviseTerms, setReviseTerms] = useState("");
  const [cancelOpen, setCancelOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);

  const [convertOpen, setConvertOpen] = useState(false);
  const [convertOwnerId, setConvertOwnerId] = useState("");
  const [convertNotes, setConvertNotes] = useState("");

  const [editValidUntil, setEditValidUntil] = useState<string | null>(null);
  const [editNotes, setEditNotes] = useState<string | null>(null);
  const [editTerms, setEditTerms] = useState<string | null>(null);

  const isDraft = quotation?.status === "draft";
  const isSent = quotation?.status === "sent";
  const isAccepted = quotation?.status === "accepted";
  const canEditDraft = Boolean(isDraft && canUpdate);
  const canRevise = Boolean(
    quotation &&
      (quotation.status === "sent" ||
        quotation.status === "rejected" ||
        quotation.status === "expired") &&
      canUpdate
  );

  const activeVersionObj = quotation?.versions.find(
    (v) => v.version_number === quotation.current_version_number
  );

  function reload() {
    setActionError(null);
    setEditValidUntil(null);
    setEditNotes(null);
    setEditTerms(null);
    void quotationQuery.refetch();
  }

  async function handleSaveHeader(event: FormEvent) {
    event.preventDefault();
    if (!quotation) return;
    setActionError(null);
    const nextValidUntil =
      editValidUntil !== null ? editValidUntil : (quotation.valid_until ?? "");
    const nextNotes = editNotes !== null ? editNotes : (quotation.notes ?? "");
    const nextTerms =
      editTerms !== null ? editTerms : (activeVersionObj?.terms_text ?? "");

    try {
      await updateQuotation.mutateAsync({
        expected_version: quotation.version,
        valid_until: nextValidUntil === "" ? null : nextValidUntil,
        notes: nextNotes.trim() === "" ? null : nextNotes.trim(),
        terms_text: nextTerms.trim() === "" ? null : nextTerms.trim(),
      });
      setEditValidUntil(null);
      setEditNotes(null);
      setEditTerms(null);
      toast({ title: "Updated draft quotation.", variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleSend() {
    if (!quotation) return;
    setActionError(null);
    try {
      await sendMutation.mutateAsync({ expected_version: quotation.version });
      toast({ title: `Sent ${quotation.quote_number}.`, variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleAccept() {
    if (!quotation) return;
    setActionError(null);
    try {
      const accepted = await acceptKey.runOnce((key) =>
        acceptMutation.mutateAsync({
          payload: { expected_version: quotation.version },
          idempotencyKey: key,
        })
      );
      if (accepted) {
        toast({ title: `Accepted ${quotation.quote_number}.`, variant: "success" });
      }
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleRejectSubmit(event: FormEvent) {
    event.preventDefault();
    if (!quotation) return;
    setActionError(null);
    try {
      await rejectMutation.mutateAsync({
        expected_version: quotation.version,
        rejection_reason: rejectionReason.trim(),
      });
      setRejectOpen(false);
      setRejectionReason("");
      toast({ title: `Rejected ${quotation.quote_number}.`, variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleReviseSubmit(event: FormEvent) {
    event.preventDefault();
    if (!quotation) return;
    setActionError(null);
    try {
      await reviseMutation.mutateAsync({
        expected_version: quotation.version,
        valid_until: reviseValidUntil || null,
        terms_text: reviseTerms.trim() || null,
      });
      setReviseOpen(false);
      setEditValidUntil(null);
      setEditNotes(null);
      setEditTerms(null);
      toast({ title: "Created new editable draft revision.", variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleCancelQuote() {
    if (!quotation) return;
    setActionError(null);
    try {
      await cancelMutation.mutateAsync({ expected_version: quotation.version });
      setCancelOpen(false);
      toast({ title: `Cancelled ${quotation.quote_number}.`, variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleDeleteQuote() {
    if (!quotation) return;
    setActionError(null);
    try {
      await deleteMutation.mutateAsync(quotation.id);
      setDeleteOpen(false);
      toast({ title: `Deleted ${quotation.quote_number}.`, variant: "success" });
      router.push("/sales/quotations");
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleConvertSubmit(event: FormEvent) {
    event.preventDefault();
    if (!quotation) return;
    setActionError(null);
    try {
      const order = await convertKey.runOnce((key) =>
        convertMutation.mutateAsync({
          payload: {
            expected_version: quotation.version,
            owner_membership_id:
              canAssignOrderOwner && convertOwnerId.trim()
                ? convertOwnerId.trim()
                : null,
            notes: convertNotes.trim() || null,
          },
          idempotencyKey: key,
        })
      );
      if (!order) return;
      setConvertOpen(false);
      toast({
        title: `Converted to Sales Order ${order.order_number}.`,
        variant: "success",
      });
      router.push(`/sales/orders/${order.id}`);
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleRemoveLine() {
    if (!quotation || !removeLineTarget) return;
    setActionError(null);
    try {
      await deleteLine.mutateAsync({
        lineId: removeLineTarget.id,
        expectedVersion: quotation.version,
      });
      setRemoveLineTarget(null);
      toast({ title: "Removed quotation line.", variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  const lineColumns: DataTableColumn<QuotationLine>[] = [
    {
      key: "line_number",
      header: "#",
      cell: (row) => <span className="tabular-nums text-muted-foreground">{row.line_number}</span>,
    },
    {
      key: "item",
      header: "Item snapshot",
      cell: (row) => (
        <div className="min-w-0">
          <div className="font-medium text-foreground">{row.name_snapshot}</div>
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            {row.sku_snapshot ? <span className="font-mono">{row.sku_snapshot}</span> : null}
            <span>{row.unit_of_measure}</span>
            {row.description_snapshot ? (
              <span className="truncate">{row.description_snapshot}</span>
            ) : null}
          </div>
        </div>
      ),
    },
    {
      key: "quantity",
      header: "Qty",
      align: "right",
      cell: (row) => <span className="tabular-nums">{row.quantity}</span>,
    },
    {
      key: "unit_price",
      header: "Unit price",
      align: "right",
      cell: (row) => (
        <span className="tabular-nums">{formatMoney(row.unit_price, row.currency)}</span>
      ),
    },
    {
      key: "discount_pct",
      header: "Discount",
      align: "right",
      cell: (row) => <span className="tabular-nums">{row.discount_pct}%</span>,
    },
    {
      key: "line_total",
      header: "Line total",
      align: "right",
      cell: (row) => (
        <span className="font-semibold tabular-nums">
          {formatMoney(row.line_total, row.currency)}
        </span>
      ),
    },
    ...(canEditDraft
      ? [
          {
            key: "actions",
            header: "Actions",
            align: "right" as const,
            cell: (row: QuotationLine) => (
              <div className="inline-flex items-center justify-end gap-1">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setEditingLine(row);
                    setLineModalOpen(true);
                  }}
                  aria-label={`Edit line ${row.line_number}`}
                >
                  <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setActionError(null);
                    setRemoveLineTarget(row);
                  }}
                  aria-label={`Remove line ${row.line_number}`}
                >
                  <Trash2 className="h-3.5 w-3.5 text-destructive" aria-hidden="true" />
                </Button>
              </div>
            ),
          },
        ]
      : []),
  ];

  const anyMutating =
    updateQuotation.isPending ||
    sendMutation.isPending ||
    acceptMutation.isPending ||
    rejectMutation.isPending ||
    reviseMutation.isPending ||
    cancelMutation.isPending ||
    deleteMutation.isPending ||
    convertMutation.isPending;

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Sales" },
              { label: "Quotations", href: "/sales/quotations" },
              { label: quotation?.quote_number ?? "Quotation" },
            ]}
          />
        }
        title={quotation?.quote_number ?? "Quotation"}
        description={
          quotation
            ? `Revision v${quotation.current_version_number} · Lock v${quotation.version} · ${quotation.currency}`
            : undefined
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button asChild variant="outline">
              <Link href="/sales/quotations">
                <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                <span>All quotations</span>
              </Link>
            </Button>

            {quotation ? (
              <>
                <SalesStatusBadge status={quotation.status} kind="quotation" />

                {isDraft && canSend ? (
                  <Button
                    type="button"
                    disabled={anyMutating}
                    onClick={() => void handleSend()}
                  >
                    <Send className="h-4 w-4" aria-hidden="true" />
                    <span>Send quotation</span>
                  </Button>
                ) : null}

                {isSent && canAccept ? (
                  <Button
                    type="button"
                    disabled={anyMutating}
                    onClick={() => void handleAccept()}
                  >
                    <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                    <span>Accept</span>
                  </Button>
                ) : null}

                {isSent && canReject ? (
                  <Button
                    type="button"
                    variant="outline"
                    disabled={anyMutating}
                    onClick={() => {
                      setActionError(null);
                      setRejectOpen(true);
                    }}
                  >
                    <XCircle className="h-4 w-4 text-destructive" aria-hidden="true" />
                    <span>Reject</span>
                  </Button>
                ) : null}

                {canRevise ? (
                  <Button
                    type="button"
                    variant="outline"
                    disabled={anyMutating}
                    onClick={() => {
                      setReviseValidUntil(quotation.valid_until ?? "");
                      setReviseTerms(activeVersionObj?.terms_text ?? "");
                      setReviseOpen(true);
                    }}
                  >
                    <RotateCcw className="h-4 w-4" aria-hidden="true" />
                    <span>Create revision</span>
                  </Button>
                ) : null}

                {(isDraft || isSent) && canReject ? (
                  <Button
                    type="button"
                    variant="outline"
                    disabled={anyMutating}
                    onClick={() => setCancelOpen(true)}
                  >
                    <span>Cancel quotation</span>
                  </Button>
                ) : null}

                {isAccepted && canConvertToOrder ? (
                  <Button
                    type="button"
                    disabled={anyMutating}
                    onClick={() => setConvertOpen(true)}
                  >
                    <ArrowRight className="h-4 w-4" aria-hidden="true" />
                    <span>Convert to Sales Order</span>
                  </Button>
                ) : null}

                {isDraft && canDelete ? (
                  <Button
                    type="button"
                    variant="ghost"
                    disabled={anyMutating}
                    onClick={() => setDeleteOpen(true)}
                    aria-label="Delete quotation"
                  >
                    <Trash2 className="h-4 w-4 text-destructive" aria-hidden="true" />
                  </Button>
                ) : null}
              </>
            ) : null}
          </div>
        }
      />

      <SalesFeedback
        error={actionError ?? quotationQuery.error}
        onReload={reload}
      />

      {quotationQuery.isLoading ? (
        <div className="space-y-4">
          <Skeleton className="h-32 w-full" />
          <Skeleton className="h-48 w-full" />
        </div>
      ) : null}

      {quotation ? (
        <>
          {!isDraft ? (
            <div
              role="status"
              className="flex items-center gap-2 rounded-lg border border-border bg-surface-subtle px-4 py-3 text-sm text-foreground"
            >
              <Lock className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              <span>
                {isAccepted
                  ? `Revision v${quotation.current_version_number} is accepted and immutable. Convert to a sales order for fulfillment and invoicing.`
                  : `Revision v${quotation.current_version_number} is ${quotation.status}; header and line edits are locked.`}
              </span>
            </div>
          ) : null}

          {quotation.rejection_reason ? (
            <Card>
              <CardHeader>
                <CardTitle>Rejection reason</CardTitle>
              </CardHeader>
              <CardContent className="text-sm text-danger-subtle-foreground">
                {quotation.rejection_reason}
              </CardContent>
            </Card>
          ) : null}

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            <Card className="lg:col-span-4">
              <CardHeader>
                <CardTitle>Totals ({quotation.currency})</CardTitle>
                <CardDescription>
                  Revision v{quotation.current_version_number} monetary breakdown
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-2 text-sm">
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Subtotal</span>
                  <span className="tabular-nums">
                    {formatMoney(quotation.subtotal_amount, quotation.currency)}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Discount total</span>
                  <span className="tabular-nums">
                    {formatMoney(quotation.discount_total, quotation.currency)}
                  </span>
                </div>
                <div className="flex justify-between border-t border-border pt-2 font-semibold">
                  <span>Grand total</span>
                  <span className="tabular-nums">
                    {formatMoney(quotation.grand_total, quotation.currency)}
                  </span>
                </div>
              </CardContent>
            </Card>

            <Card className="lg:col-span-8">
              <form onSubmit={handleSaveHeader}>
                <CardHeader>
                  <CardTitle>Quotation details</CardTitle>
                  <CardDescription>
                    Valid until {quotation.valid_until ?? "not set"}
                    {quotation.deal_id ? (
                      <>
                        {" "}
                        ·{" "}
                        <Link
                          href={`/crm/deals/${quotation.deal_id}`}
                          className="text-primary hover:underline"
                        >
                          View linked deal
                        </Link>
                      </>
                    ) : null}
                  </CardDescription>
                </CardHeader>
                <CardContent className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div className="space-y-1.5">
                    <Label htmlFor="qd-valid-until">Valid until</Label>
                    <DateInput
                      id="qd-valid-until"
                      disabled={!canEditDraft}
                      value={editValidUntil ?? quotation.valid_until ?? ""}
                      onChange={(e) => setEditValidUntil(e.target.value)}
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label>Current status</Label>
                    <div className="flex h-9 items-center">
                      <SalesStatusBadge status={quotation.status} kind="quotation" />
                    </div>
                  </div>
                  <div className="space-y-1.5 sm:col-span-2">
                    <Label htmlFor="qd-notes">Internal notes</Label>
                    <textarea
                      id="qd-notes"
                      rows={2}
                      disabled={!canEditDraft}
                      maxLength={SALES_LIMITS.MAX_TEXT_LENGTH}
                      value={editNotes ?? quotation.notes ?? ""}
                      onChange={(e) => setEditNotes(e.target.value)}
                      className="w-full rounded-md border border-border-strong bg-surface px-3 py-2 text-sm text-foreground disabled:bg-surface-subtle disabled:opacity-75"
                    />
                  </div>
                  <div className="space-y-1.5 sm:col-span-2">
                    <Label htmlFor="qd-terms">Customer terms</Label>
                    <textarea
                      id="qd-terms"
                      rows={2}
                      disabled={!canEditDraft}
                      maxLength={SALES_LIMITS.MAX_TEXT_LENGTH}
                      value={editTerms ?? activeVersionObj?.terms_text ?? ""}
                      onChange={(e) => setEditTerms(e.target.value)}
                      className="w-full rounded-md border border-border-strong bg-surface px-3 py-2 text-sm text-foreground disabled:bg-surface-subtle disabled:opacity-75"
                    />
                  </div>
                </CardContent>
                {canEditDraft ? (
                  <CardFooter className="justify-end">
                    <Button type="submit" disabled={updateQuotation.isPending}>
                      {updateQuotation.isPending ? "Saving..." : "Save details"}
                    </Button>
                  </CardFooter>
                ) : null}
              </form>
            </Card>
          </div>

          <Card>
            <CardHeader className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <CardTitle>Quotation lines ({quotation.lines.length})</CardTitle>
                <CardDescription>
                  Immutable line snapshots for revision v{quotation.current_version_number}.
                </CardDescription>
              </div>
              {canEditDraft ? (
                <Button
                  type="button"
                  size="sm"
                  disabled={quotation.lines.length >= SALES_LIMITS.MAX_LINES_PER_DOCUMENT}
                  onClick={() => {
                    setEditingLine(null);
                    setLineModalOpen(true);
                  }}
                >
                  <Plus className="h-4 w-4" aria-hidden="true" />
                  <span>Add line</span>
                </Button>
              ) : null}
            </CardHeader>
            <CardContent>
              <DataTable
                ariaLabel="Quotation lines"
                columns={lineColumns}
                rows={quotation.lines}
                rowKey={(row) => row.id}
                emptyState={
                  <EmptyState
                    title="No lines in this revision"
                    description={
                      canEditDraft
                        ? "Add catalog items before sending this quotation."
                        : "This revision has no line items."
                    }
                  />
                }
              />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Version history</CardTitle>
              <CardDescription>
                Each revision preserves issued pricing and terms snapshots.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {quotation.versions.map((ver) => (
                <div
                  key={ver.id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-border bg-surface-subtle px-4 py-3 text-sm"
                >
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold">Revision v{ver.version_number}</span>
                      <SalesStatusBadge status={ver.status} kind="quotation" />
                      {ver.version_number === quotation.current_version_number ? (
                        <Badge variant="teal">Current</Badge>
                      ) : null}
                    </div>
                    {ver.terms_text ? (
                      <p className="text-xs text-muted-foreground">{ver.terms_text}</p>
                    ) : null}
                  </div>
                  <div className="text-right tabular-nums">
                    <div className="font-semibold">
                      {formatMoney(ver.grand_total, ver.currency)}
                    </div>
                    <div className="text-xs text-muted-foreground">
                      Discount {formatMoney(ver.discount_total, ver.currency)}
                    </div>
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>

          {lineModalOpen ? (
            <DocumentLineModal
              key={editingLine?.id ?? "new-quo-line"}
              open={lineModalOpen}
              onClose={() => {
                setLineModalOpen(false);
                setEditingLine(null);
              }}
              title={editingLine ? "Edit quotation line" : "Add quotation line"}
              currency={quotation.currency}
              accountId={quotation.account_id}
              defaultPriceBookId={quotation.price_book_id}
              initial={
                editingLine
                  ? {
                      product_id: editingLine.product_id ?? "",
                      description: editingLine.description_snapshot,
                      quantity: editingLine.quantity,
                      unit_price: editingLine.unit_price,
                      discount_pct: editingLine.discount_pct,
                      product_label: editingLine.name_snapshot,
                    }
                  : null
              }
              pending={addLine.isPending || updateLine.isPending}
              onReloadConflict={reload}
              onSubmitLine={async (line) => {
                if (editingLine) {
                  await updateLine.mutateAsync({
                    lineId: editingLine.id,
                    payload: {
                      expected_version: quotation.version,
                      product_id: line.product_id,
                      description: line.description,
                      quantity: line.quantity,
                      unit_price: line.unit_price,
                      discount_pct: line.discount_pct,
                      price_book_id: line.price_book_id,
                    },
                  });
                  toast({ title: "Updated quotation line.", variant: "success" });
                } else {
                  await addLine.mutateAsync({
                    expectedVersion: quotation.version,
                    payload: {
                      product_id: line.product_id,
                      description: line.description,
                      quantity: line.quantity,
                      unit_price: line.unit_price,
                      discount_pct: line.discount_pct,
                      price_book_id: line.price_book_id,
                    },
                  });
                  toast({ title: "Added quotation line.", variant: "success" });
                }
              }}
            />
          ) : null}

          <ConfirmDialog
            open={Boolean(removeLineTarget)}
            onClose={() => setRemoveLineTarget(null)}
            onConfirm={() => void handleRemoveLine()}
            title="Remove quotation line"
            description={
              removeLineTarget
                ? `Remove line #${removeLineTarget.line_number} (${removeLineTarget.name_snapshot})?`
                : ""
            }
            confirmLabel="Remove line"
            variant="danger"
            loading={deleteLine.isPending}
          />

          <Modal
            open={rejectOpen}
            onClose={() => setRejectOpen(false)}
            title="Reject quotation"
            description="Provide a clear reason (at least 3 characters)."
          >
            <form onSubmit={handleRejectSubmit} className="space-y-4">
              <div className="space-y-1.5">
                <Label htmlFor="reject-reason">Rejection reason</Label>
                <Input
                  id="reject-reason"
                  value={rejectionReason}
                  onChange={(e) => setRejectionReason(e.target.value)}
                  minLength={3}
                  maxLength={500}
                  required
                  placeholder="Customer selected an annual billing plan instead"
                />
              </div>
              <div className="flex justify-end gap-2">
                <Button type="button" variant="outline" onClick={() => setRejectOpen(false)}>
                  Cancel
                </Button>
                <Button
                  type="submit"
                  variant="danger"
                  disabled={
                    rejectMutation.isPending || rejectionReason.trim().length < 3
                  }
                >
                  {rejectMutation.isPending ? "Rejecting..." : "Confirm reject"}
                </Button>
              </div>
            </form>
          </Modal>

          <Modal
            open={reviseOpen}
            onClose={() => setReviseOpen(false)}
            title="Create draft revision"
            description="Copies current lines cleanly into a new editable draft revision without re-pricing existing items."
          >
            <form onSubmit={handleReviseSubmit} className="space-y-4">
              <div className="space-y-1.5">
                <Label htmlFor="revise-valid-until">Valid until (optional)</Label>
                <DateInput
                  id="revise-valid-until"
                  value={reviseValidUntil}
                  onChange={(e) => setReviseValidUntil(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="revise-terms">Updated terms (optional)</Label>
                <textarea
                  id="revise-terms"
                  rows={3}
                  maxLength={SALES_LIMITS.MAX_TEXT_LENGTH}
                  value={reviseTerms}
                  onChange={(e) => setReviseTerms(e.target.value)}
                  className="w-full rounded-md border border-border-strong bg-surface px-3 py-2 text-sm text-foreground"
                />
              </div>
              <div className="flex justify-end gap-2">
                <Button type="button" variant="outline" onClick={() => setReviseOpen(false)}>
                  Cancel
                </Button>
                <Button type="submit" disabled={reviseMutation.isPending}>
                  {reviseMutation.isPending ? "Creating..." : "Create revision"}
                </Button>
              </div>
            </form>
          </Modal>

          <Modal
            open={convertOpen}
            onClose={() => setConvertOpen(false)}
            title="Convert quotation to Sales Order"
            description="Creates a draft sales order copying accepted quotation lines verbatim."
          >
            <form onSubmit={handleConvertSubmit} className="space-y-4">
              {canAssignOrderOwner ? (
                <div className="space-y-1.5">
                  <Label htmlFor="convert-owner">Order owner (optional)</Label>
                  {canListOrderOwners ? (
                    <Select
                      id="convert-owner"
                      value={convertOwnerId}
                      onChange={(e) => setConvertOwnerId(e.target.value)}
                    >
                      <option value="">Keep current / default owner</option>
                      {(ownersQuery.data ?? []).map((owner) => (
                        <option key={owner.id} value={owner.id}>
                          {owner.display_name}
                        </option>
                      ))}
                    </Select>
                  ) : (
                    <Input
                      id="convert-owner"
                      value={convertOwnerId}
                      onChange={(e) => setConvertOwnerId(e.target.value)}
                      placeholder="Optional Membership UUID"
                    />
                  )}
                </div>
              ) : null}

              <div className="space-y-1.5">
                <Label htmlFor="convert-notes">Order notes (optional)</Label>
                <textarea
                  id="convert-notes"
                  rows={2}
                  maxLength={SALES_LIMITS.MAX_TEXT_LENGTH}
                  value={convertNotes}
                  onChange={(e) => setConvertNotes(e.target.value)}
                  className="w-full rounded-md border border-border-strong bg-surface px-3 py-2 text-sm text-foreground"
                />
              </div>

              {actionError ? (
                <p role="alert" className="text-xs text-destructive">
                  {parseSalesApiError(actionError)}
                </p>
              ) : null}

              <div className="flex justify-end gap-2">
                <Button type="button" variant="outline" onClick={() => setConvertOpen(false)}>
                  Cancel
                </Button>
                <Button type="submit" disabled={convertMutation.isPending}>
                  {convertMutation.isPending ? "Converting..." : "Convert to Sales Order"}
                </Button>
              </div>
            </form>
          </Modal>

          <ConfirmDialog
            open={cancelOpen}
            onClose={() => setCancelOpen(false)}
            onConfirm={() => void handleCancelQuote()}
            title="Cancel quotation"
            description={`Cancel quotation ${quotation.quote_number}? Cancelled quotations cannot be accepted.`}
            confirmLabel="Cancel quotation"
            variant="danger"
            loading={cancelMutation.isPending}
          />

          <ConfirmDialog
            open={deleteOpen}
            onClose={() => setDeleteOpen(false)}
            onConfirm={() => void handleDeleteQuote()}
            title="Delete quotation"
            description={`Soft-delete draft quotation ${quotation.quote_number}?`}
            confirmLabel="Delete quotation"
            variant="danger"
            loading={deleteMutation.isPending}
          />
        </>
      ) : null}
    </div>
  );
}

export default function QuotationDetailPage() {
  return (
    <SalesRouteGuard
      permissions={[SALES_PERMS.QUOTATIONS_READ, SALES_PERMS.QUOTATIONS_READ_ALL]}
      title="Quotation Detail"
    >
      <QuotationDetailContent />
    </SalesRouteGuard>
  );
}
