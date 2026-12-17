"use client";

import {
  ArrowLeft,
  ArrowRightLeft,
  CheckCircle2,
  Pencil,
  Plus,
  Send,
  Trash2,
  XCircle,
} from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { PageHeader } from "@/components/layout/page-header";
import {
  PROCUREMENT_PERMS,
  ProcurementFeedback,
  ProcurementStatusBadge,
} from "@/components/procurement/procurement-helpers";
import { ProcurementRouteGuard } from "@/components/procurement/procurement-route-guard";
import {
  formatMoney,
  useIdempotencyIntent,
} from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import { useWarehouses } from "@/hooks/use-inventory";
import {
  useApproveRequisition,
  useConvertRequisitionToPo,
  useDeleteRequisition,
  useRejectRequisition,
  useRequisitionDetail,
  useSubmitRequisition,
  useSuppliers,
  useUpdateRequisition,
} from "@/hooks/use-procurement";
import { useProducts } from "@/hooks/use-sales";
import { toast } from "@/stores/toast-store";
import type {
  PurchaseRequisitionDetailRead,
  PurchaseRequisitionLineInput,
  PurchaseRequisitionLineRead,
} from "@/types/procurement";

export default function ProcurementRequisitionDetailPage() {
  return (
    <ProcurementRouteGuard
      permission={PROCUREMENT_PERMS.REQUISITIONS_READ}
      title="Procurement — Requisition Detail"
    >
      <RequisitionDetailContent />
    </ProcurementRouteGuard>
  );
}

function RequisitionDetailContent() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const prId = typeof params?.id === "string" ? params.id : "";
  const { context, hasPermission } = useAuth();

  const canUpdate = hasPermission(PROCUREMENT_PERMS.REQUISITIONS_UPDATE);
  const canSubmit = hasPermission(PROCUREMENT_PERMS.REQUISITIONS_SUBMIT);
  const canApprove = hasPermission(PROCUREMENT_PERMS.REQUISITIONS_APPROVE);
  const canReject = hasPermission(PROCUREMENT_PERMS.REQUISITIONS_REJECT);
  const canConvert = hasPermission(PROCUREMENT_PERMS.REQUISITIONS_CONVERT);
  const canReadSuppliers = hasPermission(PROCUREMENT_PERMS.SUPPLIERS_READ);
  const canReadWarehouses = hasPermission("inventory:warehouses:read");
  const canReadProducts = hasPermission("sales:products:read");

  const prQuery = useRequisitionDetail(prId, Boolean(prId));
  const pr = prQuery.data;

  const isDraft = pr?.status === "draft";
  const isSubmitted = pr?.status === "submitted";
  const isApproved = pr?.status === "approved";

  const productsQuery = useProducts(
    { is_active: true, limit: 100 },
    canUpdate && canReadProducts && isDraft
  );
  const warehousesQuery = useWarehouses(
    { is_active: true, limit: 100 },
    canReadWarehouses && (isDraft || isApproved)
  );
  const suppliersQuery = useSuppliers(
    { is_active: true, limit: 100 },
    canReadSuppliers && (isDraft || isApproved)
  );

  const updateMutation = useUpdateRequisition(prId);
  const deleteMutation = useDeleteRequisition();
  const submitMutation = useSubmitRequisition(prId);
  const approveMutation = useApproveRequisition(prId);
  const rejectMutation = useRejectRequisition(prId);
  const convertMutation = useConvertRequisitionToPo(prId);

  const submitKey = useIdempotencyIntent();
  const approveKey = useIdempotencyIntent();
  const rejectKey = useIdempotencyIntent();
  const convertKey = useIdempotencyIntent();

  const [actionError, setActionError] = useState<unknown>(null);

  // Draft editing state
  const [isEditingDraft, setIsEditingDraft] = useState(false);
  const [draftWarehouseId, setDraftWarehouseId] = useState("");
  const [draftCurrency, setDraftCurrency] = useState("USD");
  const [draftNeededBy, setDraftNeededBy] = useState("");
  const [draftJustification, setDraftJustification] = useState("");
  const [draftLines, setDraftLines] = useState<PurchaseRequisitionLineInput[]>([]);

  // Transition dialogs
  const [confirmAction, setConfirmAction] = useState<
    "submit" | "approve" | "delete" | null
  >(null);
  const [rejectOpen, setRejectOpen] = useState(false);
  const [rejectionReason, setRejectionReason] = useState("");

  // Convert-to-PO modal
  const [convertOpen, setConvertOpen] = useState(false);
  const [convertSupplierId, setConvertSupplierId] = useState("");
  const [convertWarehouseId, setConvertWarehouseId] = useState("");
  const [convertDeliveryDate, setConvertDeliveryDate] = useState("");
  const [convertNotes, setConvertNotes] = useState("");

  function resetDraftState(latest?: PurchaseRequisitionDetailRead) {
    setIsEditingDraft(false);
    setDraftWarehouseId(latest?.warehouse_id ?? "");
    setDraftCurrency(latest?.currency ?? "USD");
    setDraftNeededBy(latest?.needed_by_date ?? "");
    setDraftJustification(latest?.justification ?? "");
    setDraftLines(
      latest?.lines.map((line) => ({
        product_id: line.product_id,
        suggested_supplier_id: line.suggested_supplier_id,
        quantity: line.quantity,
        estimated_unit_cost: line.estimated_unit_cost,
        notes: line.notes ?? "",
      })) ?? []
    );
  }

  function startEditingDraft() {
    if (!pr) return;
    resetDraftState(pr);
    setActionError(null);
    setIsEditingDraft(true);
  }

  async function handleReloadAfterConflict() {
    setActionError(null);
    const refreshed = await prQuery.refetch();
    resetDraftState(refreshed.data);
  }

  async function handleSaveDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!pr) return;
    setActionError(null);
    try {
      const updated = await updateMutation.mutateAsync({
        expected_version: pr.version,
        warehouse_id: draftWarehouseId || null,
        currency: draftCurrency.trim().toUpperCase() || pr.currency,
        needed_by_date: draftNeededBy || null,
        justification: draftJustification.trim() || null,
        lines: draftLines.map((line) => ({
          product_id: line.product_id,
          suggested_supplier_id: canReadSuppliers
            ? line.suggested_supplier_id || null
            : undefined,
          quantity: line.quantity,
          estimated_unit_cost: line.estimated_unit_cost ?? "0",
          notes:
            typeof line.notes === "string" && line.notes.trim()
              ? line.notes.trim()
              : null,
        })),
      });
      resetDraftState(updated);
      toast({ title: `Updated ${updated.pr_number}.`, variant: "success" });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleConfirmedAction() {
    if (!pr || !confirmAction) return;
    setActionError(null);
    try {
      if (confirmAction === "submit") {
        const updated = await submitKey.runOnce((key) =>
          submitMutation.mutateAsync({
            payload: { expected_version: pr.version },
            idempotencyKey: key,
          })
        );
        if (updated) {
          toast({ title: `Submitted ${updated.pr_number}.`, variant: "success" });
        }
      } else if (confirmAction === "approve") {
        const updated = await approveKey.runOnce((key) =>
          approveMutation.mutateAsync({
            payload: { expected_version: pr.version },
            idempotencyKey: key,
          })
        );
        if (updated) {
          toast({ title: `Approved ${updated.pr_number}.`, variant: "success" });
        }
      } else if (confirmAction === "delete") {
        await deleteMutation.mutateAsync(pr.id);
        toast({ title: `Deleted ${pr.pr_number}.`, variant: "success" });
        router.push("/procurement/requisitions");
      }
      setConfirmAction(null);
    } catch (err) {
      setConfirmAction(null);
      setActionError(err);
    }
  }

  async function handleRejectSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!pr) return;
    setActionError(null);
    try {
      const updated = await rejectKey.runOnce((key) =>
        rejectMutation.mutateAsync({
          payload: {
            expected_version: pr.version,
            rejection_reason: rejectionReason.trim(),
          },
          idempotencyKey: key,
        })
      );
      if (updated) {
        toast({ title: `Rejected ${updated.pr_number}.`, variant: "warning" });
        setRejectOpen(false);
        setRejectionReason("");
      }
    } catch (err) {
      setRejectOpen(false);
      setActionError(err);
    }
  }

  function openConvertModal() {
    if (!pr) return;
    const firstSuggested =
      pr.lines.find((l) => l.suggested_supplier_id)?.suggested_supplier_id ?? "";
    setConvertSupplierId(firstSuggested);
    setConvertWarehouseId(pr.warehouse_id ?? "");
    setConvertDeliveryDate("");
    setConvertNotes(pr.justification ?? "");
    convertKey.resetKey();
    setConvertOpen(true);
  }

  async function handleConvertSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!pr) return;
    setActionError(null);
    try {
      const createdPo = await convertKey.runOnce((key) =>
        convertMutation.mutateAsync({
          payload: {
            expected_version: pr.version,
            supplier_id: convertSupplierId,
            warehouse_id: convertWarehouseId || null,
            expected_delivery_date: convertDeliveryDate || null,
            notes: convertNotes.trim() || null,
          },
          idempotencyKey: key,
        })
      );
      if (!createdPo) return;
      toast({
        title: `Converted ${pr.pr_number} into ${createdPo.po_number}.`,
        variant: "success",
      });
      setConvertOpen(false);
      router.push(`/procurement/orders/${createdPo.id}`);
    } catch (err) {
      setActionError(err);
    }
  }

  if (prQuery.isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-64" />
        <Skeleton className="h-48 w-full" />
      </div>
    );
  }

  if (prQuery.isError || !pr) {
    return (
      <ErrorState
        title="Requisition not found"
        message={
          prQuery.error instanceof Error
            ? prQuery.error.message
            : "This requisition could not be loaded."
        }
        onRetry={() => void prQuery.refetch()}
      />
    );
  }

  const products = productsQuery.data?.items ?? [];
  const warehouses = warehousesQuery.data?.items ?? [];
  const suppliers = suppliersQuery.data?.items ?? [];
  const isOwnDoc =
    Boolean(context?.active_organization?.membership_id) &&
    context?.active_organization?.membership_id === pr.requester_membership_id;

  const lineColumns: DataTableColumn<PurchaseRequisitionLineRead>[] = [
    {
      key: "line_number",
      header: "#",
      cell: (row) => <span className="tabular-nums">{row.line_number}</span>,
    },
    {
      key: "product",
      header: "Product",
      cell: (row) => (
        <div className="min-w-0 space-y-0.5">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-mono text-xs font-medium text-foreground">{row.sku}</span>
            {row.product_type === "service" ? (
              <Badge variant="secondary">Service — Not receivable</Badge>
            ) : null}
          </div>
          <p className="text-xs text-muted-foreground">
            {row.product_name} ({row.unit_of_measure})
          </p>
        </div>
      ),
    },
    {
      key: "supplier",
      header: "Suggested Supplier",
      cell: (row) => (
        <span className="text-xs text-muted-foreground">
          {row.suggested_supplier_name ?? "—"}
        </span>
      ),
    },
    {
      key: "quantity",
      header: "Quantity",
      align: "right",
      cell: (row) => <span className="font-medium tabular-nums">{row.quantity}</span>,
    },
    {
      key: "unit_cost",
      header: "Est. Unit Cost",
      align: "right",
      cell: (row) => (
        <span className="tabular-nums">
          {formatMoney(row.estimated_unit_cost, row.currency)}
        </span>
      ),
    },
    {
      key: "line_total",
      header: "Line Total",
      align: "right",
      cell: (row) => (
        <span className="font-medium tabular-nums">
          {formatMoney(row.line_total, row.currency)}
        </span>
      ),
    },
  ];

  const transitionBusy =
    submitMutation.isPending ||
    approveMutation.isPending ||
    rejectMutation.isPending ||
    deleteMutation.isPending;

  return (
    <div className="min-w-0 space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Overview", href: "/dashboard" },
              { label: "Requisitions", href: "/procurement/requisitions" },
              { label: pr.pr_number },
            ]}
          />
        }
        title={pr.pr_number}
        description={`Requested by ${pr.requester_name} · ${
          pr.warehouse_code ? `${pr.warehouse_code} (${pr.warehouse_name ?? ""})` : "Any warehouse"
        } · v${pr.version}`}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" variant="outline" asChild>
              <Link href="/procurement/requisitions">
                <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                <span>Back</span>
              </Link>
            </Button>

            {isDraft && canUpdate && !isEditingDraft ? (
              <Button type="button" variant="outline" onClick={startEditingDraft}>
                <Pencil className="h-4 w-4" aria-hidden="true" />
                <span>Edit draft</span>
              </Button>
            ) : null}

            {isDraft && canSubmit && !isEditingDraft ? (
              <Button
                type="button"
                disabled={transitionBusy}
                onClick={() => {
                  submitKey.resetKey();
                  setConfirmAction("submit");
                }}
              >
                <Send className="h-4 w-4" aria-hidden="true" />
                <span>Submit</span>
              </Button>
            ) : null}

            {isDraft && canUpdate && !isEditingDraft ? (
              <Button
                type="button"
                variant="danger"
                disabled={transitionBusy}
                onClick={() => setConfirmAction("delete")}
              >
                <Trash2 className="h-4 w-4" aria-hidden="true" />
                <span>Delete</span>
              </Button>
            ) : null}

            {isSubmitted && canApprove ? (
              <Button
                type="button"
                disabled={transitionBusy}
                onClick={() => {
                  approveKey.resetKey();
                  setConfirmAction("approve");
                }}
              >
                <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                <span>Approve</span>
              </Button>
            ) : null}

            {isSubmitted && canReject ? (
              <Button
                type="button"
                variant="danger"
                disabled={transitionBusy}
                onClick={() => {
                  rejectKey.resetKey();
                  setRejectOpen(true);
                }}
              >
                <XCircle className="h-4 w-4" aria-hidden="true" />
                <span>Reject</span>
              </Button>
            ) : null}

            {isApproved && canConvert ? (
              <Button type="button" onClick={openConvertModal}>
                <ArrowRightLeft className="h-4 w-4" aria-hidden="true" />
                <span>Convert to PO</span>
              </Button>
            ) : null}
          </div>
        }
      />

      {isSubmitted && canApprove && isOwnDoc ? (
        <div
          role="note"
          className="rounded-lg border border-warning-border bg-warning-subtle px-4 py-2.5 text-xs text-warning-subtle-foreground"
        >
          You are the requester of {pr.pr_number}. Unless self-approval is enabled in Organization Settings, another approver is required.
        </div>
      ) : null}

      <ProcurementFeedback
        error={actionError}
        onReload={() => void handleReloadAfterConflict()}
      />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Status</CardDescription>
            <CardTitle>
              <ProcurementStatusBadge status={pr.status} />
            </CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Estimated Total</CardDescription>
            <CardTitle className="tabular-nums">
              {formatMoney(pr.estimated_total, pr.currency)}
            </CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Needed By</CardDescription>
            <CardTitle className="text-base">{pr.needed_by_date ?? "Unspecified"}</CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Decision</CardDescription>
            <CardTitle className="text-sm font-medium">
              {pr.approver_name
                ? `Approved by ${pr.approver_name}`
                : pr.rejecter_name
                  ? `Rejected by ${pr.rejecter_name}`
                  : "Pending decision"}
            </CardTitle>
          </CardHeader>
        </Card>
      </div>

      {pr.justification || pr.rejection_reason ? (
        <Card>
          <CardContent className="space-y-2 pt-5 text-sm">
            {pr.justification ? (
              <div>
                <p className="text-xs text-muted-foreground">Justification</p>
                <p className="text-foreground">{pr.justification}</p>
              </div>
            ) : null}
            {pr.rejection_reason ? (
              <div>
                <p className="text-xs text-destructive">Rejection Reason</p>
                <p className="text-destructive">{pr.rejection_reason}</p>
              </div>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      {isEditingDraft ? (
        <Card>
          <CardHeader>
            <CardTitle>Edit Draft Requisition</CardTitle>
            <CardDescription>
              Saves with expected_version={pr.version}.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={(event) => void handleSaveDraft(event)} className="space-y-4">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <div className="space-y-1.5">
                  <Label htmlFor="edit-pr-warehouse">Warehouse</Label>
                  <Select
                    id="edit-pr-warehouse"
                    value={draftWarehouseId}
                    onChange={(e) => setDraftWarehouseId(e.target.value)}
                  >
                    <option value="">Any warehouse</option>
                    {warehouses.map((wh) => (
                      <option key={wh.id} value={wh.id}>
                        {wh.code} — {wh.name}
                      </option>
                    ))}
                  </Select>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="edit-pr-currency">Currency</Label>
                  <Input
                    id="edit-pr-currency"
                    value={draftCurrency}
                    onChange={(e) => setDraftCurrency(e.target.value.toUpperCase())}
                    maxLength={3}
                    required
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="edit-pr-needed">Needed By</Label>
                  <Input
                    id="edit-pr-needed"
                    type="date"
                    value={draftNeededBy}
                    onChange={(e) => setDraftNeededBy(e.target.value)}
                  />
                </div>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="edit-pr-justification">Justification</Label>
                <Input
                  id="edit-pr-justification"
                  value={draftJustification}
                  onChange={(e) => setDraftJustification(e.target.value)}
                  maxLength={2000}
                />
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <Label>Lines</Label>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() =>
                      setDraftLines((prev) => [
                        ...prev,
                        {
                          product_id: "",
                          suggested_supplier_id: null,
                          quantity: "1",
                          estimated_unit_cost: "0.00",
                          notes: "",
                        },
                      ])
                    }
                  >
                    <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Add line</span>
                  </Button>
                </div>

                {draftLines.map((line, index) => (
                  <div
                    key={index}
                    className="grid grid-cols-1 gap-3 rounded-lg border border-border bg-surface-subtle p-3 sm:grid-cols-12"
                  >
                    <div className="space-y-1 sm:col-span-5">
                      <Label htmlFor={`edit-line-prod-${index}`}>Product *</Label>
                      <Select
                        id={`edit-line-prod-${index}`}
                        value={line.product_id}
                        onChange={(e) =>
                          setDraftLines((prev) =>
                            prev.map((item, i) =>
                              i === index ? { ...item, product_id: e.target.value } : item
                            )
                          )
                        }
                        required
                      >
                        <option value="">Select product...</option>
                        {products.map((prod) => (
                          <option key={prod.id} value={prod.id}>
                            {prod.sku} — {prod.name} ({prod.product_type})
                          </option>
                        ))}
                      </Select>
                    </div>
                    {canReadSuppliers ? (
                      <div className="space-y-1 sm:col-span-3">
                        <Label htmlFor={`edit-line-sup-${index}`}>Suggested Supplier</Label>
                        <Select
                          id={`edit-line-sup-${index}`}
                          value={line.suggested_supplier_id ?? ""}
                          onChange={(e) =>
                            setDraftLines((prev) =>
                              prev.map((item, i) =>
                                i === index
                                  ? { ...item, suggested_supplier_id: e.target.value || null }
                                  : item
                              )
                            )
                          }
                        >
                          <option value="">None</option>
                          {suppliers.map((sup) => (
                            <option key={sup.id} value={sup.id}>
                              {sup.code} — {sup.name}
                            </option>
                          ))}
                        </Select>
                      </div>
                    ) : null}
                    <div className="space-y-1 sm:col-span-2">
                      <Label htmlFor={`edit-line-qty-${index}`}>Qty *</Label>
                      <Input
                        id={`edit-line-qty-${index}`}
                        type="number"
                        step="0.0001"
                        min="0.0001"
                        value={line.quantity}
                        onChange={(e) =>
                          setDraftLines((prev) =>
                            prev.map((item, i) =>
                              i === index ? { ...item, quantity: e.target.value } : item
                            )
                          )
                        }
                        required
                      />
                    </div>
                    <div className="space-y-1 sm:col-span-2">
                      <Label htmlFor={`edit-line-cost-${index}`}>Est. Cost</Label>
                      <Input
                        id={`edit-line-cost-${index}`}
                        type="number"
                        step="0.0001"
                        min="0"
                        value={line.estimated_unit_cost ?? "0.00"}
                        onChange={(e) =>
                          setDraftLines((prev) =>
                            prev.map((item, i) =>
                              i === index
                                ? { ...item, estimated_unit_cost: e.target.value }
                                : item
                            )
                          )
                        }
                      />
                    </div>
                  </div>
                ))}
              </div>

              <div className="flex flex-wrap justify-end gap-2">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => resetDraftState(pr)}
                >
                  Cancel edit
                </Button>
                <Button type="submit" disabled={updateMutation.isPending}>
                  Save draft
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      ) : (
        <DataTable
          ariaLabel="Requisition line items"
          columns={lineColumns}
          rows={pr.lines}
          rowKey={(row) => row.id}
          minWidthClassName="min-w-[680px]"
        />
      )}

      <ConfirmDialog
        open={Boolean(confirmAction)}
        onClose={() => setConfirmAction(null)}
        onConfirm={() => void handleConfirmedAction()}
        title={
          confirmAction === "submit"
            ? "Submit requisition?"
            : confirmAction === "approve"
              ? "Approve requisition?"
              : "Delete draft requisition?"
        }
        description={
          confirmAction === "submit"
            ? `Submit ${pr.pr_number} for approval? Draft lines will be locked.`
            : confirmAction === "approve"
              ? `Approve ${pr.pr_number}? Approved requisitions can be converted into purchase orders.`
              : `Delete ${pr.pr_number}?`
        }
        confirmLabel={
          confirmAction === "submit"
            ? "Submit"
            : confirmAction === "approve"
              ? "Approve"
              : "Delete"
        }
        variant={confirmAction === "delete" ? "danger" : "primary"}
        loading={transitionBusy}
      />

      <Modal
        open={rejectOpen}
        onClose={() => setRejectOpen(false)}
        title={`Reject ${pr.pr_number}`}
        description="Provide a reason recorded on the requisition audit trail."
      >
        <form onSubmit={(event) => void handleRejectSubmit(event)} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="pr-reject-reason">Rejection Reason *</Label>
            <Input
              id="pr-reject-reason"
              value={rejectionReason}
              onChange={(e) => setRejectionReason(e.target.value)}
              maxLength={1000}
              required
              placeholder="Budget exceeded or wrong specification..."
            />
          </div>
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setRejectOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="danger" disabled={rejectMutation.isPending}>
              Confirm reject
            </Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={convertOpen}
        onClose={() => setConvertOpen(false)}
        title={`Convert ${pr.pr_number} to Purchase Order`}
        description="Select a supplier and receiving warehouse to generate a draft PO."
      >
        <form onSubmit={(event) => void handleConvertSubmit(event)} className="space-y-4">
          <ProcurementFeedback error={actionError} />
          <div className="space-y-1.5">
            <Label htmlFor="convert-supplier">Supplier *</Label>
            <Select
              id="convert-supplier"
              value={convertSupplierId}
              onChange={(e) => setConvertSupplierId(e.target.value)}
              required
            >
              <option value="">Select supplier...</option>
              {suppliers.map((sup) => (
                <option key={sup.id} value={sup.id}>
                  {sup.code} — {sup.name} ({sup.currency})
                </option>
              ))}
            </Select>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="convert-warehouse">Receiving Warehouse *</Label>
            <Select
              id="convert-warehouse"
              value={convertWarehouseId}
              onChange={(e) => setConvertWarehouseId(e.target.value)}
              required
            >
              <option value="">Select warehouse...</option>
              {warehouses.map((wh) => (
                <option key={wh.id} value={wh.id}>
                  {wh.code} — {wh.name}
                </option>
              ))}
            </Select>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="convert-delivery">Expected Delivery Date</Label>
            <Input
              id="convert-delivery"
              type="date"
              value={convertDeliveryDate}
              onChange={(e) => setConvertDeliveryDate(e.target.value)}
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="convert-notes">Notes</Label>
            <Input
              id="convert-notes"
              value={convertNotes}
              onChange={(e) => setConvertNotes(e.target.value)}
              maxLength={2000}
            />
          </div>

          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setConvertOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={convertMutation.isPending}>
              Create Purchase Order
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
