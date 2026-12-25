"use client";

import { AlertTriangle, CheckCircle2, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import {
  ApFeedback,
  ApMatchStatusBadge,
  formatApValueOrUnavailable,
} from "@/components/finance/ap-helpers";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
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
import { Modal } from "@/components/ui/modal";
import { Skeleton } from "@/components/ui/skeleton";
import { useApproveApBillMatchOverride, useApBillMatchDetails } from "@/hooks/use-ap";
import { toast } from "@/stores/toast-store";

interface Props {
  billId: string;
  billVersion: number;
  canOverrideMatch: boolean;
  isDraft: boolean;
  onOverrideApproved?: () => void;
}

export function ApMatchDetailsPanel({
  billId,
  billVersion,
  canOverrideMatch,
  isDraft,
  onOverrideApproved,
}: Props) {
  const matchQuery = useApBillMatchDetails(billId, Boolean(billId));
  const overrideMutation = useApproveApBillMatchOverride();
  const overrideKey = useIdempotencyIntent();

  const [overrideOpen, setOverrideOpen] = useState(false);
  const [overrideReason, setOverrideReason] = useState("");
  const [actionError, setActionError] = useState<unknown>(null);

  const data = matchQuery.data;

  async function handleApproveOverride(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setActionError(null);
    const cleaned = overrideReason.trim();
    if (cleaned.length < 3) {
      setActionError(new Error("Enter a justification (at least 3 characters)."));
      return;
    }
    try {
      const updated = await overrideKey.runOnce((key) =>
        overrideMutation.mutateAsync({
          billId,
          payload: { expected_version: billVersion, reason: cleaned },
          idempotencyKey: key,
        })
      );
      if (updated) {
        setOverrideOpen(false);
        setOverrideReason("");
        toast({ title: "Match override approved.", variant: "success" });
        await matchQuery.refetch();
        onOverrideApproved?.();
      }
    } catch (err) {
      setActionError(err);
    }
  }

  if (matchQuery.isLoading) {
    return <Skeleton className="h-48 w-full" />;
  }
  if (matchQuery.isError || !data) {
    return (
      <ErrorState
        message="Could not load authoritative 3-way match details."
        onRetry={() => void matchQuery.refetch()}
      />
    );
  }

  const hasOverbilling = data.lines.some((ln) => ln.qty_within_limit === false);
  const hasHistoricalIssue = data.lines.some(
    (ln) =>
      ln.availability_status === "historical_mismatch" ||
      ln.availability_status === "unavailable"
  );
  const canSubmitOverride =
    canOverrideMatch &&
    isDraft &&
    data.match_status === "mismatch_pending_override" &&
    !hasOverbilling;

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <CardTitle>Three-Way Matching</CardTitle>
            <ApMatchStatusBadge status={data.match_status} />
          </div>
          <CardDescription>
            Authoritative backend comparison (tolerance:{" "}
            <span className="font-mono tabular-nums">{data.price_tolerance_pct}%</span>
            {data.po_number ? ` · PO ${data.po_number}` : ""}). Stored accounting snapshots are
            displayed separately from live GRNI pool availability.
          </CardDescription>
        </div>

        {canSubmitOverride ? (
          <Button
            type="button"
            variant="outline"
            className="min-h-[44px] sm:min-h-0"
            onClick={() => {
              setActionError(null);
              setOverrideOpen(true);
            }}
          >
            <ShieldCheck className="mr-1.5 h-4 w-4" />
            Approve Price Override
          </Button>
        ) : null}
      </CardHeader>

      <CardContent className="space-y-4">
        {hasOverbilling ? (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-lg border border-danger/30 bg-danger-subtle px-4 py-3 text-sm text-danger"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              Quantity overbilling detected on one or more lines. Overbilling is hard-blocked and{" "}
              <strong>cannot</strong> be overridden.
            </span>
          </div>
        ) : null}

        {hasHistoricalIssue ? (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-subtle px-4 py-3 text-sm text-foreground"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
            <span>
              Live availability could not be verified for one or more lines. Unavailable values are
              shown explicitly instead of zero.
            </span>
          </div>
        ) : null}

        {data.match_override_reason ? (
          <div className="rounded-lg border border-warning/30 bg-warning-subtle px-3 py-2 text-xs text-foreground">
            <strong>Override justification:</strong> {data.match_override_reason}
            {data.match_override_at ? ` (${data.match_override_at.slice(0, 10)})` : ""}
            {isDraft ? (
              <span className="block text-muted-foreground">
                Editing bill lines, price mode, or place of supply will invalidate this override.
              </span>
            ) : null}
          </div>
        ) : null}

        <div className="overflow-x-auto">
          <table className="w-full min-w-[920px] text-left text-xs">
            <thead>
              <tr className="border-b border-border text-muted-foreground">
                <th className="py-2 pr-3">#</th>
                <th className="py-2 pr-3">Line / Source</th>
                <th className="py-2 pr-3 text-right">PO Qty / Price</th>
                <th className="py-2 pr-3 text-right">GRN Qty / Ret.</th>
                <th className="py-2 pr-3 text-right">Prev. Billed</th>
                <th className="py-2 pr-3 text-right">Remaining</th>
                <th className="py-2 pr-3 text-right">Bill Qty / Eff. Price</th>
                <th className="py-2 pr-3 text-right">Price Var.</th>
                <th className="py-2 text-right">Stored GRNI / PPV</th>
              </tr>
            </thead>
            <tbody>
              {data.lines.map((ln) => (
                <tr key={ln.bill_line_id} className="border-b border-border/50 align-top last:border-0">
                  <td className="py-2.5 pr-3 font-mono">{ln.line_number}</td>
                  <td className="py-2.5 pr-3">
                    <p className="font-medium text-foreground">{ln.description}</p>
                    <div className="mt-1 flex flex-wrap items-center gap-1.5">
                      {ln.grn_id && ln.grn_number ? (
                        <Link
                          href={`/procurement/receipts/${ln.grn_id}`}
                          className="font-mono text-primary hover:underline"
                        >
                          {ln.grn_number}
                        </Link>
                      ) : null}
                      {ln.grni_pool_kind ? (
                        <Badge variant="outline">{ln.grni_pool_kind}</Badge>
                      ) : null}
                      {ln.availability_status !== "available" ? (
                        <Badge
                          variant={
                            ln.availability_status === "historical_mismatch"
                              ? "danger"
                              : "secondary"
                          }
                        >
                          {ln.availability_status}
                        </Badge>
                      ) : null}
                    </div>
                    {ln.availability_message ? (
                      <p className="mt-1 text-[11px] text-muted-foreground">
                        {ln.availability_message}
                      </p>
                    ) : null}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                    <div>{formatApValueOrUnavailable(ln.po_qty, "—")}</div>
                    <div className="text-muted-foreground">
                      {formatApValueOrUnavailable(ln.po_effective_unit_cost, "—")}
                    </div>
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                    <div>{formatApValueOrUnavailable(ln.grn_qty_received, "—")}</div>
                    <div className="text-muted-foreground">
                      Ret: {formatApValueOrUnavailable(ln.grn_returned_qty, "—")}
                    </div>
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                    {formatApValueOrUnavailable(ln.previously_billed_qty, "—")}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                    <div>{formatApValueOrUnavailable(ln.remaining_billable_qty, "—")}</div>
                    {ln.over_billed_qty && ln.over_billed_qty !== "0.0000" ? (
                      <div className="font-semibold text-danger">
                        Over: +{ln.over_billed_qty}
                      </div>
                    ) : null}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                    <div className={ln.qty_within_limit === false ? "font-semibold text-danger" : ""}>
                      {ln.current_bill_qty}
                    </div>
                    <div className="text-muted-foreground">{ln.bill_effective_unit_price}</div>
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                    {ln.price_variance_per_unit === null ? (
                      "—"
                    ) : (
                      <span
                        className={
                          ln.price_within_tolerance ? "text-success" : "font-semibold text-danger"
                        }
                      >
                        {ln.price_variance_per_unit}
                        {ln.price_variance_pct !== null ? ` (${ln.price_variance_pct}%)` : ""}
                        {ln.price_within_tolerance ? (
                          <CheckCircle2 className="ml-1 inline h-3 w-3" />
                        ) : null}
                      </span>
                    )}
                  </td>
                  <td className="py-2.5 text-right font-mono tabular-nums">
                    <div>GRNI: {ln.stored_grni_amount}</div>
                    <div className="text-muted-foreground">PPV: {ln.stored_ppv_amount}</div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>

      <Modal
        open={overrideOpen}
        onClose={() => setOverrideOpen(false)}
        title="Approve Price Variance Override"
        description="Permission-gated override for price discrepancies only. Quantity overbilling cannot be overridden. Editing bill lines/pricing later invalidates this approval."
      >
        <form onSubmit={(e) => void handleApproveOverride(e)} className="space-y-4">
          <ApFeedback error={actionError} fallback="Could not approve match override." />
          <div className="space-y-1.5">
            <Label htmlFor="override-reason">Mandatory Justification *</Label>
            <Input
              id="override-reason"
              required
              minLength={3}
              maxLength={500}
              value={overrideReason}
              onChange={(e) => setOverrideReason(e.target.value)}
              placeholder="Explain approved price variance..."
              className="min-h-[44px] sm:min-h-0"
            />
          </div>
          <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-4">
            <Button
              type="button"
              variant="outline"
              className="min-h-[44px] sm:min-h-0"
              onClick={() => setOverrideOpen(false)}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              className="min-h-[44px] sm:min-h-0"
              disabled={overrideMutation.isPending}
            >
              Confirm Override Approval
            </Button>
          </div>
        </form>
      </Modal>
    </Card>
  );
}
