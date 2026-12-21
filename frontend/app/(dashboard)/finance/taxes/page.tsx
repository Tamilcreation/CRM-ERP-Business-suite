"use client";

import { AlertTriangle, Edit3, Plus, Search, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";

import {
  AR_PERMS,
  ArFeedback,
  TAX_REGIME_OPTIONS,
} from "@/components/finance/ar-helpers";
import { FINANCE_PERMS } from "@/components/finance/finance-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useCreateTaxRate,
  useDeleteTaxRate,
  useTaxRates,
  useUpdateTaxRate,
} from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import { useFinanceAccounts } from "@/hooks/use-finance";
import { toast } from "@/stores/toast-store";
import type { TaxRateRead, TaxRegime } from "@/types/ar";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export default function TaxRatesPage() {
  const { hasPermission } = useAuth();
  const canManage = hasPermission(AR_PERMS.TAXES_MANAGE);
  const canReadAccounts = hasPermission(FINANCE_PERMS.ACCOUNTS_READ);

  const [q, setQ] = useState("");
  const [regimeFilter, setRegimeFilter] = useState("");
  const [activeFilter, setActiveFilter] = useState("");
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<TaxRateRead | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<TaxRateRead | null>(null);
  const [actionError, setActionError] = useState<unknown>(null);

  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [taxRegime, setTaxRegime] = useState<TaxRegime>("gst");
  const [ratePct, setRatePct] = useState("18.000");
  const [cgstPct, setCgstPct] = useState("9.000");
  const [sgstPct, setSgstPct] = useState("9.000");
  const [igstPct, setIgstPct] = useState("18.000");
  const [outCgstId, setOutCgstId] = useState("");
  const [outSgstId, setOutSgstId] = useState("");
  const [outIgstId, setOutIgstId] = useState("");
  const [effectiveFrom, setEffectiveFrom] = useState(todayIso());
  const [effectiveTo, setEffectiveTo] = useState("");
  const [isActive, setIsActive] = useState(true);
  const [isRcmEligible, setIsRcmEligible] = useState(false);

  const taxRatesQuery = useTaxRates({
    q: q.trim() || undefined,
    tax_regime: (regimeFilter as TaxRegime) || undefined,
    is_active: activeFilter === "" ? undefined : activeFilter === "active",
    limit: 100,
  });
  const accountsQuery = useFinanceAccounts(
    { is_group: false, is_active: true, limit: 100 },
    canReadAccounts && modalOpen
  );
  const createMutation = useCreateTaxRate();
  const updateMutation = useUpdateTaxRate();
  const deleteMutation = useDeleteTaxRate();
  const createIntent = useIdempotencyIntent();

  const liabilityAccounts = (accountsQuery.data?.items ?? []).filter(
    (a) => a.account_type === "liability"
  );

  function openCreate() {
    setEditing(null);
    setActionError(null);
    setCode("");
    setName("");
    setTaxRegime("gst");
    setRatePct("18.000");
    setCgstPct("9.000");
    setSgstPct("9.000");
    setIgstPct("18.000");
    setOutCgstId("");
    setOutSgstId("");
    setOutIgstId("");
    setEffectiveFrom(todayIso());
    setEffectiveTo("");
    setIsActive(true);
    setIsRcmEligible(false);
    setModalOpen(true);
  }

  function openEdit(rate: TaxRateRead) {
    setEditing(rate);
    setActionError(null);
    setCode(rate.code);
    setName(rate.name);
    setTaxRegime((rate.tax_regime as TaxRegime) || "gst");
    setRatePct(rate.rate_pct);
    setCgstPct(rate.cgst_rate_pct);
    setSgstPct(rate.sgst_rate_pct);
    setIgstPct(rate.igst_rate_pct);
    setOutCgstId(rate.output_cgst_account_id ?? "");
    setOutSgstId(rate.output_sgst_account_id ?? "");
    setOutIgstId(rate.output_igst_account_id ?? "");
    setEffectiveFrom(rate.effective_from);
    setEffectiveTo(rate.effective_to ?? "");
    setIsActive(rate.is_active);
    setIsRcmEligible(rate.is_reverse_charge_eligible);
    setModalOpen(true);
  }

  function handleRegimeChange(next: TaxRegime) {
    setTaxRegime(next);
    if (next !== "gst") {
      setRatePct("0.000");
      setCgstPct("0.000");
      setSgstPct("0.000");
      setIgstPct("0.000");
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setActionError(null);
    try {
      if (editing) {
        await updateMutation.mutateAsync({
          rateId: editing.id,
          payload: {
            expected_version: editing.version,
            name: name.trim(),
            tax_regime: taxRegime,
            rate_pct: ratePct.trim(),
            cgst_rate_pct: cgstPct.trim(),
            sgst_rate_pct: sgstPct.trim(),
            igst_rate_pct: igstPct.trim(),
            output_cgst_account_id: outCgstId || null,
            output_sgst_account_id: outSgstId || null,
            output_igst_account_id: outIgstId || null,
            effective_from: effectiveFrom,
            effective_to: effectiveTo || null,
            is_active: isActive,
            is_reverse_charge_eligible: isRcmEligible,
          },
        });
        toast({ title: `Tax rate ${editing.code} updated.`, variant: "success" });
      } else {
        await createIntent.runOnce(async (key) => {
          await createMutation.mutateAsync({
            payload: {
              code: code.trim().toUpperCase(),
              name: name.trim(),
              tax_regime: taxRegime,
              rate_pct: ratePct.trim(),
              cgst_rate_pct: cgstPct.trim(),
              sgst_rate_pct: sgstPct.trim(),
              igst_rate_pct: igstPct.trim(),
              output_cgst_account_id: outCgstId || null,
              output_sgst_account_id: outSgstId || null,
              output_igst_account_id: outIgstId || null,
              effective_from: effectiveFrom,
              effective_to: effectiveTo || null,
              is_active: isActive,
              is_reverse_charge_eligible: isRcmEligible,
            },
            idempotencyKey: key,
          });
        });
        toast({ title: `Tax rate ${code.trim().toUpperCase()} created.`, variant: "success" });
      }
      setModalOpen(false);
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleToggleActive(rate: TaxRateRead) {
    setActionError(null);
    try {
      await updateMutation.mutateAsync({
        rateId: rate.id,
        payload: {
          expected_version: rate.version,
          is_active: !rate.is_active,
        },
      });
      toast({
        title: `${rate.code} ${rate.is_active ? "deactivated" : "activated"}.`,
        variant: "success",
      });
    } catch (err) {
      setActionError(err);
    }
  }

  async function handleConfirmDelete() {
    if (!deleteTarget) return;
    setActionError(null);
    try {
      await deleteMutation.mutateAsync({
        rateId: deleteTarget.id,
        expectedVersion: deleteTarget.version,
      });
      toast({ title: `Tax rate ${deleteTarget.code} deleted.`, variant: "success" });
      setDeleteTarget(null);
    } catch (err) {
      setActionError(err);
    }
  }

  const rates = taxRatesQuery.data?.items ?? [];

  return (
    <FinanceRouteGuard
      permission={AR_PERMS.TAXES_READ}
      title="Tax Rates"
    >
      <div className="space-y-6">
        <Breadcrumbs
          items={[
            { label: "Finance", href: "/finance" },
            { label: "Tax Rates" },
          ]}
        />

        <PageHeader
          title="Tax & GST Rates"
          description="Tenant-scoped tax rate catalog with effective dates and output GST liability account links."
          actions={
            canManage ? (
              <Button
                type="button"
                className="min-h-[44px] sm:min-h-0"
                onClick={openCreate}
              >
                <Plus className="mr-1.5 h-4 w-4" />
                New tax rate
              </Button>
            ) : undefined
          }
        />

        <div
          role="note"
          className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-subtle px-4 py-3 text-sm text-warning-subtle-foreground"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <p>
            <strong>CA verification required:</strong> No standard GST rates are
            auto-seeded by the platform. Configure only the rates applicable to
            your HSN/SAC codes and have a qualified Chartered Accountant (CA)
            verify all tax rates and GL mappings before issuing production
            invoices.
          </p>
        </div>

        <ArFeedback
          error={actionError}
          fallback="Tax rate operation failed."
          onReload={() => {
            setActionError(null);
            void taxRatesQuery.refetch();
            setModalOpen(false);
          }}
        />

        <Card>
          <CardContent className="space-y-4 p-4 sm:p-6">
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  aria-label="Search tax rates"
                  placeholder="Search code or name..."
                  className="pl-9"
                  value={q}
                  onChange={(e) => setQ(e.target.value)}
                />
              </div>
              <Select
                aria-label="Filter by tax regime"
                value={regimeFilter}
                onChange={(e) => setRegimeFilter(e.target.value)}
              >
                <option value="">All regimes</option>
                {TAX_REGIME_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </Select>
              <Select
                aria-label="Filter by active status"
                value={activeFilter}
                onChange={(e) => setActiveFilter(e.target.value)}
              >
                <option value="">All statuses</option>
                <option value="active">Active only</option>
                <option value="inactive">Inactive only</option>
              </Select>
            </div>

            {taxRatesQuery.isLoading ? (
              <div className="space-y-2">
                <Skeleton className="h-10 w-full" />
                <Skeleton className="h-10 w-full" />
                <Skeleton className="h-10 w-full" />
              </div>
            ) : taxRatesQuery.isError ? (
              <ErrorState
                message="Could not load tax rates."
                onRetry={() => void taxRatesQuery.refetch()}
              />
            ) : rates.length === 0 ? (
              <EmptyState
                title="No tax rates configured"
                description="No standard GST rates are auto-seeded. Add your CA-verified GST, exempt, nil-rated, or non-GST rates."
                action={
                  canManage ? (
                    <Button type="button" onClick={openCreate}>
                      <Plus className="mr-1.5 h-4 w-4" />
                      Add first tax rate
                    </Button>
                  ) : undefined
                }
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[760px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-border text-xs uppercase tracking-wide text-muted-foreground">
                      <th className="py-2.5 pr-4">Code</th>
                      <th className="py-2.5 pr-4">Name</th>
                      <th className="py-2.5 pr-4">Regime</th>
                      <th className="py-2.5 pr-4 text-right">Total %</th>
                      <th className="py-2.5 pr-4 text-right">CGST / SGST / IGST</th>
                      <th className="py-2.5 pr-4">Effective</th>
                      <th className="py-2.5 pr-4">Status</th>
                      {canManage ? (
                        <th className="py-2.5 text-right">Actions</th>
                      ) : null}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {rates.map((rate) => (
                      <tr key={rate.id} className="hover:bg-surface-hover">
                        <td className="py-3 pr-4 font-mono font-medium">
                          {rate.code}
                        </td>
                        <td className="py-3 pr-4">{rate.name}</td>
                        <td className="py-3 pr-4">
                          <Badge variant={rate.tax_regime === "gst" ? "teal" : "secondary"}>
                            {rate.tax_regime.replace(/_/g, " ").toUpperCase()}
                          </Badge>
                        </td>
                        <td className="py-3 pr-4 text-right font-mono tabular-nums">
                          {rate.rate_pct}%
                        </td>
                        <td className="py-3 pr-4 text-right font-mono text-xs tabular-nums text-muted-foreground">
                          {rate.cgst_rate_pct}% / {rate.sgst_rate_pct}% / {rate.igst_rate_pct}%
                        </td>
                        <td className="py-3 pr-4 font-mono text-xs text-muted-foreground">
                          {rate.effective_from}
                          {rate.effective_to ? ` → ${rate.effective_to}` : " onward"}
                        </td>
                        <td className="py-3 pr-4">
                          <Badge variant={rate.is_active ? "success" : "secondary"}>
                            {rate.is_active ? "Active" : "Inactive"}
                          </Badge>
                        </td>
                        {canManage ? (
                          <td className="py-3 text-right">
                            <div className="flex justify-end gap-2">
                              <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                className="min-h-[44px] sm:min-h-0"
                                onClick={() => void handleToggleActive(rate)}
                              >
                                {rate.is_active ? "Deactivate" : "Activate"}
                              </Button>
                              <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                aria-label={`Edit ${rate.code}`}
                                className="min-h-[44px] sm:min-h-0"
                                onClick={() => openEdit(rate)}
                              >
                                <Edit3 className="h-3.5 w-3.5" />
                              </Button>
                              <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                aria-label={`Delete ${rate.code}`}
                                className="min-h-[44px] text-danger sm:min-h-0"
                                onClick={() => setDeleteTarget(rate)}
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </Button>
                            </div>
                          </td>
                        ) : null}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>

        <Modal
          open={modalOpen}
          onClose={() => setModalOpen(false)}
          title={editing ? `Edit Tax Rate: ${editing.code}` : "New Tax Rate"}
        >
          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
            <ArFeedback
              error={actionError}
              fallback="Failed to save tax rate."
              onReload={() => {
                setActionError(null);
                void taxRatesQuery.refetch();
                setModalOpen(false);
              }}
            />

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="taxCode">Code</Label>
                <Input
                  id="taxCode"
                  required
                  maxLength={32}
                  disabled={Boolean(editing)}
                  value={code}
                  onChange={(e) => setCode(e.target.value.toUpperCase())}
                  placeholder="GST18"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="taxRegime">Regime</Label>
                <Select
                  id="taxRegime"
                  value={taxRegime}
                  onChange={(e) =>
                    handleRegimeChange(e.target.value as TaxRegime)
                  }
                >
                  {TAX_REGIME_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </Select>
              </div>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="taxName">Name</Label>
              <Input
                id="taxName"
                required
                maxLength={120}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Standard GST 18% (verify with CA)"
              />
            </div>

            <div className="grid gap-3 sm:grid-cols-4">
              <div className="space-y-1.5">
                <Label htmlFor="taxRatePct">Total %</Label>
                <Input
                  id="taxRatePct"
                  required
                  value={ratePct}
                  disabled={taxRegime !== "gst"}
                  onChange={(e) => setRatePct(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="taxCgstPct">CGST %</Label>
                <Input
                  id="taxCgstPct"
                  required
                  value={cgstPct}
                  disabled={taxRegime !== "gst"}
                  onChange={(e) => setCgstPct(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="taxSgstPct">SGST %</Label>
                <Input
                  id="taxSgstPct"
                  required
                  value={sgstPct}
                  disabled={taxRegime !== "gst"}
                  onChange={(e) => setSgstPct(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="taxIgstPct">IGST %</Label>
                <Input
                  id="taxIgstPct"
                  required
                  value={igstPct}
                  disabled={taxRegime !== "gst"}
                  onChange={(e) => setIgstPct(e.target.value)}
                />
              </div>
            </div>

            {taxRegime === "gst" && canReadAccounts ? (
              <div className="grid gap-3 sm:grid-cols-3">
                <div className="space-y-1.5">
                  <Label htmlFor="outCgstAcct">Output CGST Account</Label>
                  <Select
                    id="outCgstAcct"
                    value={outCgstId}
                    onChange={(e) => setOutCgstId(e.target.value)}
                  >
                    <option value="">Default / none</option>
                    {liabilityAccounts.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.code} — {a.name}
                      </option>
                    ))}
                  </Select>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="outSgstAcct">Output SGST Account</Label>
                  <Select
                    id="outSgstAcct"
                    value={outSgstId}
                    onChange={(e) => setOutSgstId(e.target.value)}
                  >
                    <option value="">Default / none</option>
                    {liabilityAccounts.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.code} — {a.name}
                      </option>
                    ))}
                  </Select>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="outIgstAcct">Output IGST Account</Label>
                  <Select
                    id="outIgstAcct"
                    value={outIgstId}
                    onChange={(e) => setOutIgstId(e.target.value)}
                  >
                    <option value="">Default / none</option>
                    {liabilityAccounts.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.code} — {a.name}
                      </option>
                    ))}
                  </Select>
                </div>
              </div>
            ) : null}

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="taxEffectiveFrom">Effective from</Label>
                <Input
                  id="taxEffectiveFrom"
                  type="date"
                  required
                  value={effectiveFrom}
                  onChange={(e) => setEffectiveFrom(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="taxEffectiveTo">Effective to (optional)</Label>
                <Input
                  id="taxEffectiveTo"
                  type="date"
                  value={effectiveTo}
                  onChange={(e) => setEffectiveTo(e.target.value)}
                />
              </div>
            </div>

            <div className="flex flex-wrap gap-6 text-sm">
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={isActive}
                  onChange={(e) => setIsActive(e.target.checked)}
                />
                Active
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={isRcmEligible}
                  onChange={(e) => setIsRcmEligible(e.target.checked)}
                />
                Reverse-charge eligible (deferred in 3D-1)
              </label>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <Button
                type="button"
                variant="outline"
                className="min-h-[44px] sm:min-h-0"
                onClick={() => setModalOpen(false)}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                className="min-h-[44px] sm:min-h-0"
                disabled={createMutation.isPending || updateMutation.isPending}
              >
                {editing ? "Save changes" : "Create tax rate"}
              </Button>
            </div>
          </form>
        </Modal>

        <ConfirmDialog
          open={Boolean(deleteTarget)}
          title={`Delete tax rate ${deleteTarget?.code ?? ""}?`}
          description="Tax rates referenced by issued invoices cannot be deleted; deactivate them instead."
          confirmLabel="Delete"
          variant="danger"
          onClose={() => setDeleteTarget(null)}
          onConfirm={() => void handleConfirmDelete()}
          loading={deleteMutation.isPending}
        />
      </div>
    </FinanceRouteGuard>
  );
}
