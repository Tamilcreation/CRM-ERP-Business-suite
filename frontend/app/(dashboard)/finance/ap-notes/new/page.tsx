"use client";

import { useQueries } from "@tanstack/react-query";
import { ArrowLeft, Plus, Save, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, type FormEvent } from "react";

import {
  AP_ITC_OPTIONS,
  AP_NOTE_REASON_OPTIONS,
  AP_NOTE_TYPE_OPTIONS,
  AP_PERMS,
  ApCaReviewNotice,
  ApFeedback,
} from "@/components/finance/ap-helpers";
import { FINANCE_PERMS } from "@/components/finance/finance-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { compareQty4 } from "@/components/procurement/procurement-helpers";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import {
  fetchAllApPages,
  useAllGoodsReceipts,
  useAllTaxRates,
  useApBill,
  useCreateApNote,
} from "@/hooks/use-ap";
import { useAllFinanceAccounts } from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import { useActiveTenantId } from "@/hooks/use-crm";
import { listApBills } from "@/services/ap";
import { getGoodsReceipt } from "@/services/procurement";
import { toast } from "@/stores/toast-store";
import { useQuery } from "@tanstack/react-query";
import type {
  ApNoteReasonCode,
  ApNoteType,
  ItcEligibility,
} from "@/types/ap";
import type { GoodsReceiptDetailRead } from "@/types/procurement";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

interface DraftNoteLine {
  key: string;
  original_bill_line_id: string;
  grn_reversal_line_id: string;
  is_quantity_settlement: boolean;
  offset_account_id: string;
  tax_rate_id: string;
  description: string;
  hsn_sac_code: string;
  quantity: string;
  unit_price: string;
  itc_eligibility: ItcEligibility;
}

function emptyNoteLine(index: number): DraftNoteLine {
  return {
    key: `nl-${Date.now()}-${index}-${Math.random().toString(36).slice(2, 6)}`,
    original_bill_line_id: "",
    grn_reversal_line_id: "",
    is_quantity_settlement: false,
    offset_account_id: "",
    tax_rate_id: "",
    description: "",
    hsn_sac_code: "",
    quantity: "1.0000",
    unit_price: "0.0000",
    itc_eligibility: "not_applicable",
  };
}

export default function NewApNotePage() {
  return (
    <FinanceRouteGuard permission={AP_PERMS.NOTES_CREATE} title="New AP Note">
      <Suspense fallback={<Skeleton className="h-96 w-full" />}>
        <NewApNoteContent />
      </Suspense>
    </FinanceRouteGuard>
  );
}

function NewApNoteContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const prefillBillId = searchParams.get("bill_id") ?? "";
  const prefillGrnId = searchParams.get("grn_id") ?? "";
  const prefillRevLineId = searchParams.get("grn_reversal_line_id") ?? "";

  const tenantId = useActiveTenantId();
  const { hasPermission } = useAuth();
  const canReadBills = hasPermission(AP_PERMS.BILLS_READ);
  const canReadGrns = hasPermission("procurement:receipts:read");
  const canReadAccounts = hasPermission(FINANCE_PERMS.ACCOUNTS_READ);
  const canReadTaxes = hasPermission("finance:taxes:read");

  const postedBillsQuery = useQuery({
    queryKey: ["finance", tenantId ?? "none", "ap-bills-posted-all"] as const,
    queryFn: ({ signal }) =>
      fetchAllApPages(
        (limit, offset, sig) => listApBills({ status: "posted", limit, offset }, sig),
        signal
      ),
    enabled: Boolean(tenantId && canReadBills),
  });

  const [noteType, setNoteType] = useState<ApNoteType>("debit_note");
  const [originalBillId, setOriginalBillId] = useState(prefillBillId);
  const [supplierNoteNumber, setSupplierNoteNumber] = useState("");
  const [supplierNoteDate, setSupplierNoteDate] = useState(todayIso());
  const [postingDate, setPostingDate] = useState(todayIso());
  const [reasonCode, setReasonCode] = useState<ApNoteReasonCode>(
    prefillRevLineId ? "purchase_return" : "price_correction"
  );
  const [reasonText, setReasonText] = useState("");
  const [reverseCharge, setReverseCharge] = useState(false);
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<DraftNoteLine[]>([emptyNoteLine(1)]);
  const [actionError, setActionError] = useState<unknown>(null);
  const [prefilledRev, setPrefilledRev] = useState(false);

  const selectedBillQuery = useApBill(originalBillId, Boolean(originalBillId && canReadBills));
  const selectedBill = selectedBillQuery.data;

  const accountsQuery = useAllFinanceAccounts({ is_group: false, is_active: true }, canReadAccounts);
  const taxRatesQuery = useAllTaxRates({ is_active: true }, canReadTaxes);
  const grnsQuery = useAllGoodsReceipts(
    {
      purchase_order_id: selectedBill?.purchase_order_id ?? undefined,
      status: "posted",
    },
    Boolean(selectedBill?.purchase_order_id && canReadGrns)
  );

  const grnIdsToLoad = Array.from(
    new Set([
      ...(prefillGrnId ? [prefillGrnId] : []),
      ...(grnsQuery.data?.items ?? []).slice(0, 20).map((g) => g.id),
    ])
  );

  const grnDetailQueries = useQueries({
    queries: grnIdsToLoad.map((id) => ({
      queryKey: ["procurement", tenantId ?? "none", "receipts", id] as const,
      queryFn: ({ signal }: { signal: AbortSignal }) => getGoodsReceipt(id, signal),
      enabled: Boolean(tenantId && canReadGrns && id),
    })),
  });

  const loadedGrns: GoodsReceiptDetailRead[] = grnDetailQueries
    .map((q) => q.data)
    .filter((d): d is GoodsReceiptDetailRead => Boolean(d));

  // Eligible RTS-after-billing reversal lines (never recalculated client-side!)
  const eligibleReversalLines = loadedGrns.flatMap((g) =>
    g.reversals.flatMap((rev) =>
      rev.lines
        .filter(
          (rl) =>
            rl.ap_summary_status === "available" &&
            rl.billed_qty_returned !== null &&
            rl.pending_credit_qty !== null &&
            compareQty4(rl.billed_qty_returned, "0") > 0 &&
            compareQty4(rl.pending_credit_qty, "0") > 0
        )
        .map((rl) => ({
          grnNumber: g.grn_number,
          reversalNumber: rev.reversal_number,
          line: rl,
        }))
    )
  );

  // Auto-select prefilled GRN reversal line if URL provided one
  useEffect(() => {
    if (!prefillRevLineId || prefilledRev || !selectedBill || eligibleReversalLines.length === 0) {
      return;
    }
    const found = eligibleReversalLines.find((x) => x.line.id === prefillRevLineId);
    if (!found) return;
    const matchBillLine = selectedBill.lines.find(
      (bl) => bl.grn_line_id === found.line.grn_line_id
    );
    if (matchBillLine) {
      setNoteType("debit_note");
      setReasonCode("purchase_return");
      setLines([
        {
          key: `prefill-rev-${found.line.id}`,
          original_bill_line_id: matchBillLine.id,
          grn_reversal_line_id: found.line.id,
          is_quantity_settlement: true,
          offset_account_id: "",
          tax_rate_id: matchBillLine.tax_rate_id ?? "",
          description: `RTS Settlement ${found.reversalNumber} — ${found.line.sku}`.slice(0, 240),
          hsn_sac_code: matchBillLine.hsn_sac_code_snapshot ?? "",
          quantity: found.line.pending_credit_qty ?? found.line.quantity_returned,
          unit_price: matchBillLine.effective_unit_price,
          itc_eligibility: (matchBillLine.itc_eligibility as ItcEligibility) || "not_applicable",
        },
      ]);
      setPrefilledRev(true);
    }
  }, [prefillRevLineId, prefilledRev, selectedBill, eligibleReversalLines]);

  const createMutation = useCreateApNote();
  const createKey = useIdempotencyIntent();

  const offsetAccounts = (accountsQuery.data?.items ?? []).filter(
    (a) =>
      a.is_active &&
      !a.is_group &&
      (a.account_type === "expense" || a.account_type === "asset") &&
      !["1300", "1310", "2150"].includes(a.code)
  );

  function updateLine(index: number, patch: Partial<DraftNoteLine>) {
    setLines((prev) => prev.map((ln, idx) => (idx === index ? { ...ln, ...patch } : ln)));
  }

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setActionError(null);
    if (!originalBillId) {
      setActionError(new Error("Select an original posted supplier bill."));
      return;
    }
    try {
      const created = await createKey.runOnce((key) =>
        createMutation.mutateAsync({
          payload: {
            note_type: noteType,
            original_bill_id: originalBillId,
            supplier_note_number: supplierNoteNumber.trim(),
            supplier_note_date: supplierNoteDate,
            posting_date: postingDate,
            reason_code: reasonCode,
            reason_text: reasonText.trim() || null,
            reverse_charge: reverseCharge,
            notes: notes.trim() || null,
            lines: lines.map((ln) => ({
              original_bill_line_id: ln.original_bill_line_id,
              grn_reversal_line_id: ln.is_quantity_settlement
                ? ln.grn_reversal_line_id || null
                : null,
              is_quantity_settlement: noteType === "debit_note" && ln.is_quantity_settlement,
              offset_account_id: ln.is_quantity_settlement
                ? null
                : ln.offset_account_id || null,
              tax_rate_id: ln.tax_rate_id || null,
              description: ln.description.trim(),
              hsn_sac_code: ln.hsn_sac_code.trim() || null,
              quantity: ln.quantity.trim(),
              unit_price: ln.unit_price.trim(),
              itc_eligibility: ln.itc_eligibility,
            })),
          },
          idempotencyKey: key,
        })
      );
      if (created) {
        toast({ title: "Draft AP note created.", variant: "success" });
        router.push(`/finance/ap-notes/${created.id}`);
      }
    } catch (err) {
      setActionError(err);
    }
  }

  return (
    <div className="min-w-0 space-y-6">
      <Breadcrumbs
        items={[
          { label: "Finance", href: "/finance" },
          { label: "AP Debit & Credit Notes", href: "/finance/ap-notes" },
          { label: "New AP Note" },
        ]}
      />

      <PageHeader
        title="New AP Debit / Credit Note (Draft)"
        description="Buyer perspective: AP Debit Note reduces payable (Dr 2100 AP); AP Credit Note increases payable (Cr 2100 AP). Price-only notes never restore billable stock."
        actions={
          <Button type="button" variant="outline" asChild className="min-h-[44px] sm:min-h-0">
            <Link href="/finance/ap-notes">
              <ArrowLeft className="mr-1.5 h-4 w-4" aria-hidden="true" />
              Back to notes
            </Link>
          </Button>
        }
      />

      <ApCaReviewNotice />
      <ApFeedback error={actionError} fallback="Could not create AP note draft." />

      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-6">
        <Card>
          <CardHeader>
            <CardTitle>Note Header & Original Bill</CardTitle>
            <CardDescription>
              Duplicate note identity is checked per supplier, normalized note number, and note FY.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <div className="space-y-1.5">
              <Label htmlFor="note-type">Note Direction (Buyer Perspective) *</Label>
              <Select
                id="note-type"
                value={noteType}
                onChange={(e) => setNoteType(e.target.value as ApNoteType)}
                className="min-h-[44px] sm:min-h-0"
              >
                {AP_NOTE_TYPE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label} — {opt.effectLabel}
                  </option>
                ))}
              </Select>
            </div>

            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="orig-bill">Original Posted Supplier Bill *</Label>
              <Select
                id="orig-bill"
                required
                value={originalBillId}
                onChange={(e) => {
                  setOriginalBillId(e.target.value);
                  setLines([emptyNoteLine(1)]);
                }}
                className="min-h-[44px] sm:min-h-0"
              >
                <option value="">Select posted bill...</option>
                {(postedBillsQuery.data?.items ?? []).map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.bill_number ?? b.supplier_invoice_number} · {b.supplier_name_snapshot} ·{" "}
                    {b.currency} {b.grand_total}
                  </option>
                ))}
              </Select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="sup-note-no">Supplier Note # *</Label>
              <Input
                id="sup-note-no"
                required
                maxLength={100}
                value={supplierNoteNumber}
                onChange={(e) => setSupplierNoteNumber(e.target.value)}
                placeholder="e.g. DN/2026/01"
                className="min-h-[44px] font-mono sm:min-h-0"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="sup-note-date">Supplier Note Date *</Label>
              <Input
                id="sup-note-date"
                type="date"
                required
                value={supplierNoteDate}
                onChange={(e) => setSupplierNoteDate(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="note-post-date">GL Posting Date *</Label>
              <Input
                id="note-post-date"
                type="date"
                required
                value={postingDate}
                onChange={(e) => setPostingDate(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="reason-code">Reason Code *</Label>
              <Select
                id="reason-code"
                value={reasonCode}
                onChange={(e) => setReasonCode(e.target.value as ApNoteReasonCode)}
                className="min-h-[44px] sm:min-h-0"
              >
                {AP_NOTE_REASON_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </Select>
            </div>

            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="reason-text">Reason Details</Label>
              <Input
                id="reason-text"
                maxLength={500}
                value={reasonText}
                onChange={(e) => setReasonText(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>

            <div className="flex items-center gap-2 sm:col-span-2 lg:col-span-3">
              <input
                id="note-rcm"
                type="checkbox"
                checked={reverseCharge}
                onChange={(e) => setReverseCharge(e.target.checked)}
                className="h-4 w-4 accent-primary"
              />
              <Label htmlFor="note-rcm" className="cursor-pointer font-normal">
                Reverse charge (RCM) — rejected on posting in Phase 3D-2b pending CA review
              </Label>
            </div>

            <div className="space-y-1.5 sm:col-span-2 lg:col-span-3">
              <Label htmlFor="note-notes">Internal Notes</Label>
              <Input
                id="note-notes"
                maxLength={2000}
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Note Lines</CardTitle>
            <CardDescription>
              Link each line to an original bill line. For RTS-after-billing settlement, select the
              pending GRN reversal line — the server enforces exact remaining settlement caps and
              GRNI credits.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {lines.map((ln, idx) => (
              <div
                key={ln.key}
                className="rounded-lg border border-border bg-surface-subtle p-3 sm:p-4"
              >
                <div className="mb-3 flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-semibold uppercase text-muted-foreground">
                      Line {idx + 1}
                    </span>
                    {!ln.is_quantity_settlement ? (
                      <Badge variant="secondary">Price/Tax only (does not restore qty)</Badge>
                    ) : (
                      <Badge variant="teal">RTS quantity settlement</Badge>
                    )}
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={lines.length <= 1}
                    className="min-h-[44px] sm:min-h-0"
                    onClick={() =>
                      setLines((prev) => prev.filter((_, lineIdx) => lineIdx !== idx))
                    }
                  >
                    <Trash2 className="h-4 w-4 text-danger" />
                  </Button>
                </div>

                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  <div className="space-y-1 sm:col-span-2">
                    <Label htmlFor={`orig-line-${ln.key}`}>Original Bill Line *</Label>
                    <Select
                      id={`orig-line-${ln.key}`}
                      required
                      value={ln.original_bill_line_id}
                      onChange={(e) => {
                        const blId = e.target.value;
                        const bl = selectedBill?.lines.find((b) => b.id === blId);
                        updateLine(idx, {
                          original_bill_line_id: blId,
                          description: bl ? bl.description : ln.description,
                          tax_rate_id: bl?.tax_rate_id ?? "",
                          hsn_sac_code: bl?.hsn_sac_code_snapshot ?? "",
                          unit_price: bl ? bl.effective_unit_price : ln.unit_price,
                          itc_eligibility:
                            (bl?.itc_eligibility as ItcEligibility) || "not_applicable",
                        });
                      }}
                      className="min-h-[44px] sm:min-h-0"
                    >
                      <option value="">Select bill line...</option>
                      {(selectedBill?.lines ?? []).map((bl) => (
                        <option key={bl.id} value={bl.id}>
                          #{bl.line_number} {bl.description} (billed qty {bl.quantity} @{" "}
                          {bl.effective_unit_price})
                        </option>
                      ))}
                    </Select>
                  </div>

                  {noteType === "debit_note" ? (
                    <div className="flex items-center gap-2 pt-6 sm:col-span-2">
                      <input
                        id={`is-qty-${ln.key}`}
                        type="checkbox"
                        checked={ln.is_quantity_settlement}
                        onChange={(e) =>
                          updateLine(idx, {
                            is_quantity_settlement: e.target.checked,
                            grn_reversal_line_id: e.target.checked
                              ? ln.grn_reversal_line_id
                              : "",
                          })
                        }
                        className="h-4 w-4 accent-primary"
                      />
                      <Label htmlFor={`is-qty-${ln.key}`} className="cursor-pointer font-normal">
                        Settle already-billed RTS return quantity (clears 2150 GRNI)
                      </Label>
                    </div>
                  ) : null}

                  {noteType === "debit_note" && ln.is_quantity_settlement ? (
                    <div className="space-y-1 sm:col-span-2">
                      <Label htmlFor={`rev-line-${ln.key}`}>GRN Reversal Line *</Label>
                      <Select
                        id={`rev-line-${ln.key}`}
                        required
                        value={ln.grn_reversal_line_id}
                        onChange={(e) => {
                          const revId = e.target.value;
                          const found = eligibleReversalLines.find((r) => r.line.id === revId);
                          updateLine(idx, {
                            grn_reversal_line_id: revId,
                            quantity: found?.line.pending_credit_qty ?? ln.quantity,
                          });
                        }}
                        className="min-h-[44px] sm:min-h-0"
                      >
                        <option value="">Select eligible pending RTS line...</option>
                        {eligibleReversalLines.map(({ grnNumber, reversalNumber, line }) => (
                          <option key={line.id} value={line.id}>
                            {grnNumber} / {reversalNumber} · {line.sku} (pending:{" "}
                            {line.pending_credit_qty} of {line.billed_qty_returned})
                          </option>
                        ))}
                      </Select>
                    </div>
                  ) : (
                    <div className="space-y-1 sm:col-span-2">
                      <Label htmlFor={`offset-${ln.key}`}>Offset Account</Label>
                      <Select
                        id={`offset-${ln.key}`}
                        value={ln.offset_account_id}
                        onChange={(e) => updateLine(idx, { offset_account_id: e.target.value })}
                        className="min-h-[44px] sm:min-h-0"
                      >
                        <option value="">Default from original bill line</option>
                        {offsetAccounts.map((a) => (
                          <option key={a.id} value={a.id}>
                            {a.code} — {a.name}
                          </option>
                        ))}
                      </Select>
                    </div>
                  )}

                  <div className="space-y-1 sm:col-span-2">
                    <Label htmlFor={`ndesc-${ln.key}`}>Description *</Label>
                    <Input
                      id={`ndesc-${ln.key}`}
                      required
                      maxLength={240}
                      value={ln.description}
                      onChange={(e) => updateLine(idx, { description: e.target.value })}
                      className="min-h-[44px] sm:min-h-0"
                    />
                  </div>

                  <div className="space-y-1">
                    <Label htmlFor={`nqty-${ln.key}`}>Quantity *</Label>
                    <Input
                      id={`nqty-${ln.key}`}
                      required
                      inputMode="decimal"
                      value={ln.quantity}
                      onChange={(e) => updateLine(idx, { quantity: e.target.value })}
                      className="min-h-[44px] font-mono tabular-nums sm:min-h-0"
                    />
                  </div>

                  <div className="space-y-1">
                    <Label htmlFor={`nprice-${ln.key}`}>Unit Price *</Label>
                    <Input
                      id={`nprice-${ln.key}`}
                      required
                      inputMode="decimal"
                      value={ln.unit_price}
                      onChange={(e) => updateLine(idx, { unit_price: e.target.value })}
                      className="min-h-[44px] font-mono tabular-nums sm:min-h-0"
                    />
                  </div>

                  <div className="space-y-1 sm:col-span-2">
                    <Label htmlFor={`ntax-${ln.key}`}>Tax / GST Rate</Label>
                    <Select
                      id={`ntax-${ln.key}`}
                      value={ln.tax_rate_id}
                      onChange={(e) => updateLine(idx, { tax_rate_id: e.target.value })}
                      className="min-h-[44px] sm:min-h-0"
                    >
                      <option value="">No GST / Non-taxable</option>
                      {(taxRatesQuery.data?.items ?? []).map((t) => (
                        <option key={t.id} value={t.id}>
                          {t.code} — {t.name} ({t.rate_pct}%)
                        </option>
                      ))}
                    </Select>
                  </div>

                  <div className="space-y-1 sm:col-span-2">
                    <Label htmlFor={`nitc-${ln.key}`}>ITC Eligibility</Label>
                    <Select
                      id={`nitc-${ln.key}`}
                      value={ln.itc_eligibility}
                      onChange={(e) =>
                        updateLine(idx, { itc_eligibility: e.target.value as ItcEligibility })
                      }
                      className="min-h-[44px] sm:min-h-0"
                    >
                      {AP_ITC_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </Select>
                  </div>
                </div>
              </div>
            ))}

            <Button
              type="button"
              variant="outline"
              className="min-h-[44px] sm:min-h-0"
              onClick={() => setLines((prev) => [...prev, emptyNoteLine(prev.length + 1)])}
            >
              <Plus className="mr-1.5 h-4 w-4" aria-hidden="true" />
              Add Line
            </Button>
          </CardContent>
        </Card>

        <div className="flex flex-wrap justify-end gap-2">
          <Button type="button" variant="outline" asChild className="min-h-[44px] sm:min-h-0">
            <Link href="/finance/ap-notes">Cancel</Link>
          </Button>
          <Button
            type="submit"
            disabled={createMutation.isPending}
            className="min-h-[44px] sm:min-h-0"
          >
            <Save className="mr-1.5 h-4 w-4" aria-hidden="true" />
            {createMutation.isPending ? "Saving..." : "Save Draft AP Note"}
          </Button>
        </div>
      </form>
    </div>
  );
}
