"use client";

import { Lock, Plus, RotateCcw, ShieldCheck } from "lucide-react";
import { useState, type FormEvent } from "react";

import {
  FINANCE_PERMS,
  FinanceFeedback,
  FiscalYearStatusBadge,
  PeriodStatusBadge,
} from "@/components/finance/finance-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import {
  useCloseFiscalYear,
  useCreateFiscalYear,
  useFiscalYears,
  useHardClosePeriod,
  useReopenPeriod,
  useSoftClosePeriod,
} from "@/hooks/use-finance";
import { toast } from "@/stores/toast-store";
import type { FiscalPeriodRead, FiscalYearRead } from "@/types/finance";

export default function FiscalPeriodsPage() {
  const { hasPermission } = useAuth();
  const canManageFy = hasPermission(FINANCE_PERMS.PERIODS_MANAGE);
  const canClose = hasPermission(FINANCE_PERMS.PERIODS_CLOSE);
  const canReopen = hasPermission(FINANCE_PERMS.PERIODS_REOPEN);

  const fyQuery = useFiscalYears(true);
  const createFyMutation = useCreateFiscalYear();
  const closeFyMutation = useCloseFiscalYear();
  const softCloseMutation = useSoftClosePeriod();
  const hardCloseMutation = useHardClosePeriod();
  const reopenMutation = useReopenPeriod();
  const actionIntent = useIdempotencyIntent();

  const [errorObj, setErrorObj] = useState<unknown>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [startYear, setStartYear] = useState(String(new Date().getUTCFullYear() + 1));

  const [confirmAction, setConfirmAction] = useState<{
    kind: "soft_close" | "hard_close" | "close_fy";
    targetPeriod?: FiscalPeriodRead;
    targetFy?: FiscalYearRead;
  } | null>(null);

  const [reopenTarget, setReopenTarget] = useState<FiscalPeriodRead | null>(null);
  const [reopenReason, setReopenReason] = useState("");

  async function handleCreateFy(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorObj(null);
    const parsedYear = Number(startYear);
    if (!Number.isInteger(parsedYear) || parsedYear < 2020 || parsedYear > 9999) {
      setErrorObj(new Error("Start year must be between 2020 and 9999."));
      return;
    }
    try {
      const created = await actionIntent.runOnce((idempotencyKey) =>
        createFyMutation.mutateAsync({
          payload: { start_year: parsedYear },
          idempotencyKey,
        })
      );
      if (created) {
        toast({
          title: `Created ${created.code} with ${created.periods.length} monthly periods.`,
          variant: "success",
        });
      }
      setCreateOpen(false);
    } catch (err) {
      setErrorObj(err);
    }
  }

  async function handleConfirmAction() {
    if (!confirmAction) return;
    setErrorObj(null);
    try {
      if (confirmAction.kind === "soft_close" && confirmAction.targetPeriod) {
        const target = confirmAction.targetPeriod;
        await actionIntent.runOnce((idempotencyKey) =>
          softCloseMutation.mutateAsync({
            periodId: target.id,
            payload: { expected_version: target.version },
            idempotencyKey,
          })
        );
        toast({ title: `Period ${target.code} soft-closed.`, variant: "success" });
      } else if (confirmAction.kind === "hard_close" && confirmAction.targetPeriod) {
        const target = confirmAction.targetPeriod;
        await actionIntent.runOnce((idempotencyKey) =>
          hardCloseMutation.mutateAsync({
            periodId: target.id,
            payload: { expected_version: target.version },
            idempotencyKey,
          })
        );
        toast({ title: `Period ${target.code} hard-closed.`, variant: "success" });
      } else if (confirmAction.kind === "close_fy" && confirmAction.targetFy) {
        const fy = confirmAction.targetFy;
        await actionIntent.runOnce((idempotencyKey) =>
          closeFyMutation.mutateAsync({
            fyId: fy.id,
            payload: { expected_version: fy.version },
            idempotencyKey,
          })
        );
        toast({ title: `Fiscal year ${fy.code} closed.`, variant: "success" });
      }
      setConfirmAction(null);
    } catch (err) {
      setErrorObj(err);
      setConfirmAction(null);
    }
  }

  async function handleReopenSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!reopenTarget) return;
    setErrorObj(null);
    try {
      await actionIntent.runOnce((idempotencyKey) =>
        reopenMutation.mutateAsync({
          periodId: reopenTarget.id,
          payload: {
            expected_version: reopenTarget.version,
            reason: reopenReason.trim(),
          },
          idempotencyKey,
        })
      );
      toast({ title: `Period ${reopenTarget.code} reopened.`, variant: "success" });
      setReopenTarget(null);
      setReopenReason("");
    } catch (err) {
      setErrorObj(err);
    }
  }

  const years = fyQuery.data ?? [];

  return (
    <FinanceRouteGuard
      permission={FINANCE_PERMS.PERIODS_READ}
      title="Fiscal Years & Periods"
    >
      <div className="space-y-6">
        <Breadcrumbs
          items={[
            { label: "Finance", href: "/finance" },
            { label: "Fiscal Periods" },
          ]}
        />
        <PageHeader
          title="Fiscal Years & Periods"
          description="Each fiscal year contains exactly 12 monthly accounting periods governing posting eligibility."
          actions={
            canManageFy ? (
              <Button
                type="button"
                className="min-h-[44px] sm:min-h-0"
                onClick={() => {
                  actionIntent.resetKey();
                  setErrorObj(null);
                  setCreateOpen(true);
                }}
              >
                <Plus className="mr-1.5 h-4 w-4" />
                New Fiscal Year
              </Button>
            ) : null
          }
        />

        <FinanceFeedback
          error={errorObj}
          fallback="Fiscal period action failed."
          onReload={() => {
            setErrorObj(null);
            setConfirmAction(null);
            setReopenTarget(null);
            void fyQuery.refetch();
          }}
        />

        {fyQuery.isLoading ? (
          <Skeleton className="h-64 w-full" />
        ) : fyQuery.isError ? (
          <ErrorState
            title="Unable to load fiscal years"
            message={
              fyQuery.error instanceof Error
                ? fyQuery.error.message
                : "Failed to load fiscal years."
            }
            onRetry={() => void fyQuery.refetch()}
          />
        ) : years.length === 0 ? (
          <EmptyState
            title="No fiscal years configured"
            description="Initialize Finance GL or create a fiscal year to generate 12 monthly periods."
          />
        ) : (
          <div className="space-y-6">
            {years.map((fy) => {
              const allHardClosed =
                fy.periods.length === 12 &&
                fy.periods.every((p) => p.status === "hard_closed");
              return (
                <Card key={fy.id}>
                  <CardHeader>
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <CardTitle className="flex flex-wrap items-center gap-2">
                          <span>{fy.code}</span>
                          <FiscalYearStatusBadge status={fy.status} />
                        </CardTitle>
                        <CardDescription className="tabular-nums">
                          {fy.name} · {fy.start_date} to {fy.end_date} ({fy.periods.length} periods)
                        </CardDescription>
                      </div>
                      {canClose && fy.status === "open" ? (
                        <Button
                          type="button"
                          variant="outline"
                          className="min-h-[44px] sm:min-h-0"
                          disabled={!allHardClosed}
                          onClick={() => {
                            actionIntent.resetKey();
                            setConfirmAction({ kind: "close_fy", targetFy: fy });
                          }}
                        >
                          <Lock className="mr-1.5 h-3.5 w-3.5" />
                          Close Fiscal Year
                        </Button>
                      ) : null}
                    </div>
                  </CardHeader>
                  <CardContent className="p-0">
                    <div className="overflow-x-auto">
                      <table className="w-full min-w-[680px] text-left text-sm">
                        <thead className="border-y border-border bg-surface-subtle text-xs font-medium uppercase tracking-wide text-muted-foreground">
                          <tr>
                            <th className="px-4 py-3">#</th>
                            <th className="px-4 py-3">Period</th>
                            <th className="px-4 py-3">Date Range</th>
                            <th className="px-4 py-3">Status</th>
                            <th className="px-4 py-3">Reopen Note</th>
                            <th className="px-4 py-3 text-right">Actions</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border">
                          {fy.periods.map((period) => (
                            <tr key={period.id}>
                              <td className="px-4 py-3 tabular-nums text-muted-foreground">
                                {period.period_number}
                              </td>
                              <td className="px-4 py-3 font-medium text-foreground">
                                <span className="mr-2 font-mono text-xs text-muted-foreground tabular-nums">
                                  {period.code}
                                </span>
                                {period.name}
                              </td>
                              <td className="px-4 py-3 tabular-nums text-muted-foreground">
                                {period.start_date} – {period.end_date}
                              </td>
                              <td className="px-4 py-3">
                                <PeriodStatusBadge status={period.status} />
                              </td>
                              <td className="max-w-[200px] truncate px-4 py-3 text-xs text-muted-foreground">
                                {period.reopen_reason ?? "—"}
                              </td>
                              <td className="px-4 py-3 text-right">
                                <div className="inline-flex flex-wrap justify-end gap-1.5">
                                  {canClose && period.status === "open" ? (
                                    <Button
                                      type="button"
                                      size="sm"
                                      variant="outline"
                                      className="min-h-[44px] sm:min-h-0"
                                      onClick={() => {
                                        actionIntent.resetKey();
                                        setConfirmAction({
                                          kind: "soft_close",
                                          targetPeriod: period,
                                        });
                                      }}
                                    >
                                      Soft Close
                                    </Button>
                                  ) : null}
                                  {canClose && period.status !== "hard_closed" ? (
                                    <Button
                                      type="button"
                                      size="sm"
                                      variant="secondary"
                                      className="min-h-[44px] sm:min-h-0"
                                      onClick={() => {
                                        actionIntent.resetKey();
                                        setConfirmAction({
                                          kind: "hard_close",
                                          targetPeriod: period,
                                        });
                                      }}
                                    >
                                      <ShieldCheck className="mr-1 h-3.5 w-3.5" />
                                      Hard Close
                                    </Button>
                                  ) : null}
                                  {canReopen && period.status !== "open" ? (
                                    <Button
                                      type="button"
                                      size="sm"
                                      variant="danger"
                                      className="min-h-[44px] sm:min-h-0"
                                      onClick={() => {
                                        actionIntent.resetKey();
                                        setReopenReason("");
                                        setErrorObj(null);
                                        setReopenTarget(period);
                                      }}
                                    >
                                      <RotateCcw className="mr-1 h-3.5 w-3.5" />
                                      Reopen
                                    </Button>
                                  ) : null}
                                </div>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </CardContent>
                </Card>
              );
            })}
          </div>
        )}

        <Modal
          open={createOpen}
          onClose={() => setCreateOpen(false)}
          title="Create Fiscal Year"
        >
          <form onSubmit={(e) => void handleCreateFy(e)} className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="fy-start-year">Start Calendar Year</Label>
              <Input
                id="fy-start-year"
                type="number"
                min={2020}
                max={9999}
                value={startYear}
                onChange={(e) => setStartYear(e.target.value)}
                required
                className="min-h-[44px] sm:min-h-0"
              />
              <p className="text-xs text-muted-foreground">
                Uses your organization&apos;s locked fiscal year start month and generates exactly 12 monthly periods.
              </p>
            </div>
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                className="min-h-[44px] sm:min-h-0"
                onClick={() => setCreateOpen(false)}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                className="min-h-[44px] sm:min-h-0"
                disabled={createFyMutation.isPending}
              >
                Create Fiscal Year
              </Button>
            </div>
          </form>
        </Modal>

        <ConfirmDialog
          open={Boolean(confirmAction)}
          onClose={() => setConfirmAction(null)}
          onConfirm={() => void handleConfirmAction()}
          title={
            confirmAction?.kind === "soft_close"
              ? `Soft-close period ${confirmAction.targetPeriod?.code ?? ""}?`
              : confirmAction?.kind === "hard_close"
                ? `Hard-close period ${confirmAction.targetPeriod?.code ?? ""}?`
                : `Close fiscal year ${confirmAction?.targetFy?.code ?? ""}?`
          }
          description={
            confirmAction?.kind === "soft_close"
              ? "Standard postings will be blocked. Authorized override postings require finance:periods:post_closed and a reason."
              : confirmAction?.kind === "hard_close"
                ? "All postings and reversals are blocked. Hard-close fails if any unposted draft journals exist in this period."
                : "Requires all 12 periods to be hard-closed. Reopening any period will automatically reopen this fiscal year."
          }
          confirmLabel={
            confirmAction?.kind === "soft_close"
              ? "Soft Close"
              : confirmAction?.kind === "hard_close"
                ? "Hard Close"
                : "Close Fiscal Year"
          }
          loading={
            softCloseMutation.isPending ||
            hardCloseMutation.isPending ||
            closeFyMutation.isPending
          }
        />

        <Modal
          open={Boolean(reopenTarget)}
          onClose={() => setReopenTarget(null)}
          title={`Reopen Period ${reopenTarget?.code ?? ""}`}
        >
          <form onSubmit={(e) => void handleReopenSubmit(e)} className="space-y-4">
            <FinanceFeedback
              error={errorObj}
              fallback="Unable to reopen period."
              onReload={() => {
                setErrorObj(null);
                setReopenTarget(null);
                void fyQuery.refetch();
              }}
            />
            <div className="space-y-1.5">
              <Label htmlFor="reopen-reason">Audit Reason (required)</Label>
              <Input
                id="reopen-reason"
                value={reopenReason}
                onChange={(e) => setReopenReason(e.target.value)}
                minLength={3}
                maxLength={255}
                required
                placeholder="e.g. Late audit adjustment required"
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                className="min-h-[44px] sm:min-h-0"
                onClick={() => setReopenTarget(null)}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                variant="danger"
                className="min-h-[44px] sm:min-h-0"
                disabled={reopenMutation.isPending || reopenReason.trim().length < 3}
              >
                Confirm Reopen
              </Button>
            </div>
          </form>
        </Modal>
      </div>
    </FinanceRouteGuard>
  );
}
