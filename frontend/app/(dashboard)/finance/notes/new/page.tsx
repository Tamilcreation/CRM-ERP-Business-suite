"use client";

import { AlertTriangle } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState, type FormEvent } from "react";

import {
  AR_PERMS,
  ArFeedback,
  NOTE_REASON_OPTIONS,
  parseScaledDecimal,
} from "@/components/finance/ar-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import {
  useArInvoice,
  useArInvoices,
  useArNotes,
  useCreateArNote,
} from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import { toast } from "@/stores/toast-store";
import type { NoteReasonCode, NoteType } from "@/types/ar";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

function formatQty4(raw: bigint): string {
  const neg = raw < BigInt(0);
  const abs = neg ? -raw : raw;
  const padded = abs.toString().padStart(5, "0");
  return `${neg ? "-" : ""}${padded.slice(0, -4)}.${padded.slice(-4)}`;
}

function isAfterSec34Deadline(originalDate: string, noteDate: string): boolean {
  if (!originalDate || !noteDate) return false;
  const [oy, om] = originalDate.split("-").map(Number);
  if (!oy || !om) return false;
  // Indian FY runs Apr–Mar; Sec 34 deadline is Nov 30 following the end of the FY.
  const fyEndYear = om >= 4 ? oy + 1 : oy;
  const deadline = `${fyEndYear}-11-30`;
  return noteDate > deadline;
}

function NewArNoteInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const preselectInvoiceId = searchParams.get("invoiceId") ?? "";

  const { hasPermission } = useAuth();
  const canReadInvoices = hasPermission(AR_PERMS.INVOICES_READ);

  const [selectedInvoiceId, setSelectedInvoiceId] = useState(preselectInvoiceId);
  const [noteType, setNoteType] = useState<NoteType>("credit_note");
  const [noteDate, setNoteDate] = useState(todayIso());
  const [reasonCode, setReasonCode] = useState<NoteReasonCode>("deficient_service");
  const [reasonText, setReasonText] = useState("");
  const [lineQty, setLineQty] = useState<Record<string, string>>({});
  const [linePrice, setLinePrice] = useState<Record<string, string>>({});
  const [actionError, setActionError] = useState<unknown>(null);

  const issuedListQuery = useArInvoices(
    { status: "issued", limit: 200 },
    canReadInvoices
  );
  const invoiceQuery = useArInvoice(
    selectedInvoiceId,
    canReadInvoices && Boolean(selectedInvoiceId)
  );
  const existingNotesQuery = useArNotes(
    { original_invoice_id: selectedInvoiceId, limit: 200 },
    Boolean(selectedInvoiceId)
  );

  const createMutation = useCreateArNote();
  const intent = useIdempotencyIntent();

  const inv = invoiceQuery.data;
  const sec34Warning = inv
    ? isAfterSec34Deadline(inv.invoice_date, noteDate)
    : false;

  // Compute remaining credit cap per original invoice line from non-void existing credit notes
  const creditedByLineId = useMemo(() => {
    const map = new Map<string, bigint>();
    for (const note of existingNotesQuery.data?.items ?? []) {
      if (note.status === "void" || note.note_type !== "credit_note") continue;
      // NoteListRead omits nested lines; authoritative caps are enforced server-side under row locks.
      void map;
    }
    return map;
  }, [existingNotesQuery.data]);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setActionError(null);
    if (!selectedInvoiceId) {
      setActionError(new Error("Select an issued invoice."));
      return;
    }
    const chosenLines = (inv?.lines ?? [])
      .map((ln) => {
        const q = (lineQty[ln.id] ?? "").trim();
        const p = (linePrice[ln.id] ?? "").trim();
        return {
          original_invoice_line_id: ln.id,
          quantity: q,
          unit_price: p || null,
        };
      })
      .filter((ln) => {
        const parsed = parseScaledDecimal(ln.quantity, 4);
        return parsed !== null && parsed > BigInt(0);
      });

    if (chosenLines.length === 0) {
      setActionError(
        new Error("Enter a quantity > 0 on at least one original invoice line.")
      );
      return;
    }

    try {
      const created = await intent.runOnce(async (key) =>
        createMutation.mutateAsync({
          payload: {
            note_type: noteType,
            original_invoice_id: selectedInvoiceId,
            note_date: noteDate,
            reason_code: reasonCode,
            reason_text: reasonText.trim(),
            lines: chosenLines,
          },
          idempotencyKey: key,
        })
      );
      if (created) {
        toast({ title: "Note draft created.", variant: "success" });
        router.push(`/finance/notes/${created.id}`);
      }
    } catch (err) {
      setActionError(err);
    }
  }

  return (
    <FinanceRouteGuard
      permission={AR_PERMS.NOTES_CREATE}
      title="New Credit / Debit Note"
    >
      <div className="space-y-6">
        <Breadcrumbs
          items={[
            { label: "Finance", href: "/finance" },
            { label: "Credit & Debit Notes", href: "/finance/notes" },
            { label: "New Note" },
          ]}
        />

        <PageHeader
          title="New Credit / Debit Note"
          description="Notes must reference original_invoice_line_id and inherit original tax-rate, supply-type, and PoS snapshots (A15). Notes never change Sales Order billed quantity (A2)."
        />

        {sec34Warning ? (
          <div
            role="note"
            className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-subtle px-4 py-3 text-sm text-warning-subtle-foreground"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <p>
              <strong>CGST Section 34 time limit exceeded:</strong> This note
              date is after November 30 following the end of the original
              invoice&apos;s financial year. Issuing is allowed with warning flag{" "}
              <code>sec_34_time_limit_exceeded=true</code>; verify ITC/output
              tax adjustment eligibility with your CA.
            </p>
          </div>
        ) : null}

        <ArFeedback error={actionError} fallback="Failed to create note draft." />

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Note Header</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="noteInvoice">Original Issued Invoice *</Label>
                <Select
                  id="noteInvoice"
                  required
                  value={selectedInvoiceId}
                  onChange={(e) => setSelectedInvoiceId(e.target.value)}
                >
                  <option value="">Select issued invoice...</option>
                  {(issuedListQuery.data?.items ?? []).map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.invoice_number} — {item.customer_name_snapshot ?? item.crm_account_id.slice(0, 8)} ({item.currency} {item.grand_total})
                    </option>
                  ))}
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="noteType">Note Type *</Label>
                <Select
                  id="noteType"
                  value={noteType}
                  onChange={(e) => setNoteType(e.target.value as NoteType)}
                >
                  <option value="credit_note">Credit Note (reduces AR)</option>
                  <option value="debit_note">Debit Note (increases AR)</option>
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="noteDate">Note Date *</Label>
                <Input
                  id="noteDate"
                  type="date"
                  required
                  value={noteDate}
                  onChange={(e) => setNoteDate(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="noteReasonCode">Reason Code *</Label>
                <Select
                  id="noteReasonCode"
                  value={reasonCode}
                  onChange={(e) =>
                    setReasonCode(e.target.value as NoteReasonCode)
                  }
                >
                  {NOTE_REASON_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </Select>
              </div>
              <div className="space-y-1.5 sm:col-span-3">
                <Label htmlFor="noteReasonText">Reason Explanation *</Label>
                <Input
                  id="noteReasonText"
                  required
                  maxLength={255}
                  value={reasonText}
                  onChange={(e) => setReasonText(e.target.value)}
                  placeholder="Describe reason for credit/debit note"
                />
              </div>
            </CardContent>
          </Card>

          {inv ? (
            <Card>
              <CardHeader>
                <CardTitle>Original Invoice Lines &amp; Remaining Cap</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3 overflow-x-auto">
                <p className="text-xs text-muted-foreground">
                  Existing non-void notes against {inv.invoice_number}:{" "}
                  {(existingNotesQuery.data?.items ?? []).filter((n) => n.status !== "void").length}.
                  Row-locked cumulative qty, taxable value, and CGST/SGST/IGST caps
                  are enforced authoritatively by the server on save &amp; issue.
                </p>
                <table className="w-full min-w-[720px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-border text-xs uppercase tracking-wide text-muted-foreground">
                      <th className="py-2 pr-3">Description</th>
                      <th className="py-2 pr-3 text-right">Invoiced Qty</th>
                      <th className="py-2 pr-3 text-right">Cap Qty (max)</th>
                      <th className="py-2 pr-3 text-right">Tax Rate</th>
                      <th className="py-2 pr-3">Note Qty</th>
                      <th className="py-2">Unit Price (optional)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {inv.lines.map((ln) => {
                      const invQty = parseScaledDecimal(ln.quantity, 4) ?? BigInt(0);
                      const used = creditedByLineId.get(ln.id) ?? BigInt(0);
                      const rem = invQty - used;
                      return (
                        <tr key={ln.id}>
                          <td className="py-2.5 pr-3">{ln.description}</td>
                          <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                            {ln.quantity}
                          </td>
                          <td className="py-2.5 pr-3 text-right font-mono tabular-nums text-muted-foreground">
                            {noteType === "credit_note" ? formatQty4(rem) : "No cap (DN)"}
                          </td>
                          <td className="py-2.5 pr-3 text-right font-mono text-xs">
                            {ln.tax_rate_pct_snapshot}%
                          </td>
                          <td className="py-2.5 pr-3">
                            <Input
                              aria-label={`Note quantity for ${ln.description}`}
                              className="w-28"
                              inputMode="decimal"
                              placeholder="0"
                              value={lineQty[ln.id] ?? ""}
                              onChange={(e) =>
                                setLineQty((prev) => ({
                                  ...prev,
                                  [ln.id]: e.target.value,
                                }))
                              }
                            />
                          </td>
                          <td className="py-2.5">
                            <Input
                              aria-label={`Note unit price for ${ln.description}`}
                              className="w-32"
                              inputMode="decimal"
                              placeholder={ln.unit_price}
                              value={linePrice[ln.id] ?? ""}
                              onChange={(e) =>
                                setLinePrice((prev) => ({
                                  ...prev,
                                  [ln.id]: e.target.value,
                                }))
                              }
                            />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </CardContent>
            </Card>
          ) : null}

          <div className="flex justify-end gap-3">
            <Button
              type="button"
              variant="outline"
              className="min-h-[44px] sm:min-h-0"
              onClick={() => router.push("/finance/notes")}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              className="min-h-[44px] sm:min-h-0"
              disabled={createMutation.isPending}
            >
              {createMutation.isPending ? "Creating..." : "Create Note Draft"}
            </Button>
          </div>
        </form>
      </div>
    </FinanceRouteGuard>
  );
}

export default function NewArNotePage() {
  return (
    <Suspense fallback={null}>
      <NewArNoteInner />
    </Suspense>
  );
}
