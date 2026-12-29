"use client";

import { AlertTriangle, CheckCircle2, Download } from "lucide-react";
import { useState } from "react";

import {
  AP_PERMS,
  ApCaReviewNotice,
  ApFeedback,
} from "@/components/finance/ap-helpers";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useApControlReconciliation,
  useGrniControlReconciliation,
} from "@/hooks/use-ap";
import { useAuth } from "@/hooks/use-auth";
import { exportApBillsCsv } from "@/services/ap";
import { toast } from "@/stores/toast-store";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export function ApControlPanel() {
  const { hasPermission } = useAuth();
  const canRead = hasPermission(AP_PERMS.RECONCILIATION_READ);
  const canExport = hasPermission(AP_PERMS.BILLS_EXPORT);

  const [asOfDate, setAsOfDate] = useState(todayIso());
  const [exporting, setExporting] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);

  const reconQuery = useApControlReconciliation(asOfDate, canRead);
  const recon = reconQuery.data;

  if (!canRead) return null;

  async function handleExportBills() {
    setActionError(null);
    setExporting(true);
    try {
      const csvText = await exportApBillsCsv({});
      const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `ap-bills-as-of-${asOfDate}.csv`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast({ title: "Exported supplier bills CSV.", variant: "success" });
    } catch (err) {
      setActionError(err);
    } finally {
      setExporting(false);
    }
  }

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-1">
          <CardTitle>AP Control Reconciliation (2100)</CardTitle>
          <CardDescription>
            Historical tie-out comparing AP subledger (bills + credit notes − debit notes) against
            the GL AP control account. Manual journals appear separately under manual_or_other.
          </CardDescription>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1">
            <Label htmlFor="apReconAsOf">As-of Date</Label>
            <Input
              id="apReconAsOf"
              type="date"
              value={asOfDate}
              onChange={(e) => setAsOfDate(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            />
          </div>
          {canExport ? (
            <Button
              type="button"
              variant="outline"
              disabled={exporting}
              className="min-h-[44px] sm:min-h-0"
              onClick={() => void handleExportBills()}
            >
              <Download className="mr-1.5 h-4 w-4" aria-hidden="true" />
              {exporting ? "Exporting..." : "Export Bills CSV"}
            </Button>
          ) : null}
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        <ApCaReviewNotice />
        <ApFeedback error={actionError} fallback="Could not export AP bills CSV." />

        {reconQuery.isLoading ? (
          <Skeleton className="h-44 w-full" />
        ) : reconQuery.isError || !recon ? (
          <ErrorState
            message="AP control reconciliation data is unavailable. Incomplete values are never displayed as zero."
            onRetry={() => void reconQuery.refetch()}
          />
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface-subtle px-4 py-3">
              <div>
                <p className="text-sm font-medium">
                  Control Account:{" "}
                  <span className="font-mono">{recon.ap_account_code}</span>
                </p>
                <p className="text-xs text-muted-foreground">
                  As of {recon.as_of_date} ({recon.currency}) · Includes applied supplier
                  payments from Phase 3D-3b
                </p>
              </div>
              <Badge variant={recon.is_reconciled ? "success" : "danger"}>
                {recon.is_reconciled ? (
                  <span className="flex items-center gap-1">
                    <CheckCircle2 className="h-3.5 w-3.5" /> Reconciled (0.00 variance)
                  </span>
                ) : (
                  <span className="flex items-center gap-1">
                    <AlertTriangle className="h-3.5 w-3.5" /> Variance detected
                  </span>
                )}
              </Badge>
            </div>

            <div className="grid gap-4 md:grid-cols-2">
              <div className="space-y-2 rounded-lg border border-border p-4 text-sm">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  AP Subledger (Buyer Perspective)
                </p>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Posted supplier bills (+)</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.bills_total}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">AP credit notes (+)</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.credit_notes_total}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">AP debit notes (−)</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.debit_notes_total}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Net applied payments (−)</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.net_applied_payments}
                  </span>
                </div>
                <div className="flex justify-between border-t border-border pt-2 font-semibold">
                  <span>Subledger balance</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.subledger_balance}
                  </span>
                </div>
              </div>

              <div className="space-y-2 rounded-lg border border-border p-4 text-sm">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  GL Control Account Breakdown
                </p>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">AP module posted</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.gl_ap_module_posted}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Payments module posted</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.gl_payments_module_posted}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">manual_or_other (manual JEs)</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.gl_manual_or_other}
                  </span>
                </div>
                <div className="flex justify-between border-t border-border pt-2 font-semibold">
                  <span>GL control balance</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.gl_control_balance}
                  </span>
                </div>
                <div className="flex justify-between pt-1 font-semibold">
                  <span>Variance (Subledger − GL)</span>
                  <span
                    className={`font-mono tabular-nums ${
                      recon.is_reconciled ? "text-success" : "text-danger"
                    }`}
                  >
                    {recon.currency} {recon.variance}
                  </span>
                </div>
              </div>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function GrniControlPanel() {
  const { hasPermission } = useAuth();
  const canRead = hasPermission(AP_PERMS.RECONCILIATION_READ);
  const [asOfDate, setAsOfDate] = useState(todayIso());

  const reconQuery = useGrniControlReconciliation(asOfDate, canRead);
  const recon = reconQuery.data;

  if (!canRead) return null;

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-1">
          <CardTitle>GRNI Control Reconciliation (2150)</CardTitle>
          <CardDescription>
            Tie-out of opening seeded GRNI, post-cutover GRN accruals, unbilled & billed RTS
            reversals, posted bill clearings, and AP return-note credits against GL 2150.
          </CardDescription>
        </div>
        <div className="space-y-1">
          <Label htmlFor="grniReconAsOf">As-of Date</Label>
          <Input
            id="grniReconAsOf"
            type="date"
            value={asOfDate}
            onChange={(e) => setAsOfDate(e.target.value)}
            className="min-h-[44px] sm:min-h-0"
          />
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        {reconQuery.isLoading ? (
          <Skeleton className="h-44 w-full" />
        ) : reconQuery.isError || !recon ? (
          <ErrorState
            message="GRNI reconciliation data is unavailable. Incomplete values are never displayed as zero."
            onRetry={() => void reconQuery.refetch()}
          />
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface-subtle px-4 py-3">
              <div>
                <p className="text-sm font-medium">
                  Control Account:{" "}
                  <span className="font-mono">{recon.grni_account_code}</span>
                </p>
                <p className="text-xs text-muted-foreground">
                  As of {recon.as_of_date} ({recon.currency})
                </p>
              </div>
              <Badge variant={recon.is_reconciled ? "success" : "danger"}>
                {recon.is_reconciled ? (
                  <span className="flex items-center gap-1">
                    <CheckCircle2 className="h-3.5 w-3.5" /> Reconciled (0.00 variance)
                  </span>
                ) : (
                  <span className="flex items-center gap-1">
                    <AlertTriangle className="h-3.5 w-3.5" /> Attention required
                  </span>
                )}
              </Badge>
            </div>

            {recon.unexplained_residuals.length > 0 ? (
              <div
                role="alert"
                className="space-y-1.5 rounded-lg border border-danger/30 bg-danger-subtle px-4 py-3 text-xs text-danger"
              >
                <p className="font-semibold">
                  Unexplained historical GRNI residuals detected ({recon.unexplained_residuals.length}):
                </p>
                <ul className="list-disc space-y-0.5 pl-4">
                  {recon.unexplained_residuals.map((msg, idx) => (
                    <li key={idx}>{msg}</li>
                  ))}
                </ul>
              </div>
            ) : null}

            <div className="grid gap-4 md:grid-cols-2">
              <div className="space-y-2 rounded-lg border border-border p-4 text-sm">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  GRNI Subledger Components
                </p>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Opening seeded GRNI</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.opening_seeded_grni}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Post-cutover GRN credits (+)</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.post_cutover_grn_credits}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Unbilled RTS debits (−)</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.unbilled_rts_debits}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Billed RTS pending debits (−)</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.billed_rts_pending_debits}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Posted bill GRNI debits (−)</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.posted_bill_grni_debits}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Posted return note credits (+)</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.posted_return_note_credits}
                  </span>
                </div>
                <div className="flex justify-between border-t border-border pt-2 font-semibold">
                  <span>Subledger GRNI balance</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.subledger_grni_balance}
                  </span>
                </div>
              </div>

              <div className="space-y-2 rounded-lg border border-border p-4 text-sm">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  GL 2150 Breakdown
                </p>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Procurement & AP posted</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.gl_procurement_ap_posted}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">manual_or_other (manual JEs)</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.gl_manual_or_other}
                  </span>
                </div>
                <div className="flex justify-between border-t border-border pt-2 font-semibold">
                  <span>GL GRNI balance</span>
                  <span className="font-mono tabular-nums">
                    {recon.currency} {recon.gl_grni_balance}
                  </span>
                </div>
                <div className="flex justify-between pt-1 font-semibold">
                  <span>Variance (Subledger − GL)</span>
                  <span
                    className={`font-mono tabular-nums ${
                      recon.is_reconciled ? "text-success" : "text-danger"
                    }`}
                  >
                    {recon.currency} {recon.variance}
                  </span>
                </div>
              </div>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
