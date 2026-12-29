"use client";

import { CheckCircle2, Edit2, Plus, ShieldCheck } from "lucide-react";
import { useState, type FormEvent } from "react";

import { FINANCE_PERMS } from "@/components/finance/finance-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import {
  PAYMENT_METHOD_OPTIONS,
  PaymentsCaNotice,
  PaymentsFeedback,
  RECEIPTS_PERMS,
  paymentMethodLabel,
} from "@/components/finance/payments-helpers";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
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
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAllFinanceAccounts } from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import {
  useActivateReceipts,
  useCreatePaymentAccount,
  usePaymentAccounts,
  useReceiptsSettings,
  useUpdatePaymentAccount,
} from "@/hooks/use-payments";
import { toast } from "@/stores/toast-store";
import type {
  PaymentAccountKind,
  PaymentAccountRead,
  PaymentMethod,
} from "@/types/payments";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export default function ReceiptSettingsPage() {
  return (
    <FinanceRouteGuard
      permission={RECEIPTS_PERMS.MANAGE_SETTINGS}
      title="Receipt Settings & Payment Accounts"
    >
      <ReceiptSettingsContent />
    </FinanceRouteGuard>
  );
}

function ReceiptSettingsContent() {
  const { hasPermission } = useAuth();
  const canReadAccts = hasPermission(FINANCE_PERMS.ACCOUNTS_READ);

  const settingsQuery = useReceiptsSettings(true);
  const accountsQuery = usePaymentAccounts(undefined, true);
  const glAssetsQuery = useAllFinanceAccounts(
    { account_type: "asset", is_group: false, is_active: true },
    canReadAccts
  );
  const glLiabilitiesQuery = useAllFinanceAccounts(
    { account_type: "liability", is_group: false, is_active: true },
    canReadAccts
  );

  const activateMutation = useActivateReceipts();
  const createAcctMutation = useCreatePaymentAccount();
  const updateAcctMutation = useUpdatePaymentAccount();
  const activateIntent = useIdempotencyIntent();
  const createAcctIntent = useIdempotencyIntent();

  const settings = settingsQuery.data;
  const accounts = accountsQuery.data?.items ?? [];
  const activeMatchingAccounts = accounts.filter(
    (a) =>
      a.is_active &&
      (!settings?.functional_currency || a.currency === settings.functional_currency)
  );
  const advanceCandidates = (glLiabilitiesQuery.data?.items ?? []).filter(
    (a) =>
      !a.is_contra &&
      a.account_subtype !== "accounts_payable" &&
      a.account_subtype !== "grni" &&
      a.account_subtype !== "deferred_revenue"
  );
  const default2410 = advanceCandidates.find(
    (a) => a.account_subtype === "customer_advances"
  );

  // Activation form state (never auto-activates)
  const [selectedAdvAcctId, setSelectedAdvAcctId] = useState("");
  const [allowSelfPost, setAllowSelfPost] = useState(false);
  const [activateConfirm, setActivateConfirm] = useState("");
  const [activateError, setActivateError] = useState<unknown>(null);

  // Create payment account form
  const [createOpen, setCreateOpen] = useState(false);
  const [acctKind, setAcctKind] = useState<PaymentAccountKind>("bank");
  const [glAcctId, setGlAcctId] = useState("");
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [maskedLabel, setMaskedLabel] = useState("");
  const [effectiveFrom, setEffectiveFrom] = useState(todayIso());
  const [effectiveTo, setEffectiveTo] = useState("");
  const [selectedMethods, setSelectedMethods] = useState<PaymentMethod[]>([
    "bank_transfer",
    "upi",
  ]);
  const [acctError, setAcctError] = useState<unknown>(null);

  // Edit payment account modal
  const [editing, setEditing] = useState<PaymentAccountRead | null>(null);
  const [editName, setEditName] = useState("");
  const [editMasked, setEditMasked] = useState("");
  const [editEffectiveTo, setEditEffectiveTo] = useState("");
  const [editActive, setEditActive] = useState(true);
  const [editMethods, setEditMethods] = useState<PaymentMethod[]>([]);
  const [editError, setEditError] = useState<unknown>(null);

  const allowedMethodsForKind = PAYMENT_METHOD_OPTIONS.filter((opt) =>
    acctKind === "cash" ? !opt.isBank : opt.isBank
  );

  function toggleMethod(
    list: PaymentMethod[],
    method: PaymentMethod,
    setter: (next: PaymentMethod[]) => void
  ) {
    if (list.includes(method)) {
      if (list.length === 1) return;
      setter(list.filter((m) => m !== method));
    } else {
      setter([...list, method]);
    }
  }

  function handleKindChange(nextKind: PaymentAccountKind) {
    setAcctKind(nextKind);
    setSelectedMethods(nextKind === "cash" ? ["cash"] : ["bank_transfer", "upi"]);
  }

  async function handleActivate(e: FormEvent) {
    e.preventDefault();
    if (activateConfirm !== "ACTIVATE") return;
    setActivateError(null);
    try {
      await activateIntent.runOnce(async (key) => {
        await activateMutation.mutateAsync({
          payload: {
            default_advance_account_id:
              selectedAdvAcctId || default2410?.id || null,
            allow_self_post: allowSelfPost,
          },
          idempotencyKey: key,
        });
      });
      setActivateConfirm("");
      toast({
        title: "Customer receipts activated.",
        variant: "success",
      });
    } catch (err) {
      setActivateError(err);
    }
  }

  async function handleCreateAccount(e: FormEvent) {
    e.preventDefault();
    setAcctError(null);
    try {
      await createAcctIntent.runOnce(async (key) => {
        await createAcctMutation.mutateAsync({
          payload: {
            gl_account_id: glAcctId,
            account_kind: acctKind,
            code: code.trim(),
            name: name.trim(),
            masked_label: maskedLabel.trim() || null,
            method_allowlist: selectedMethods,
            effective_from: effectiveFrom,
            effective_to: effectiveTo || null,
          },
          idempotencyKey: key,
        });
      });
      setCreateOpen(false);
      setCode("");
      setName("");
      setMaskedLabel("");
      setEffectiveTo("");
      toast({ title: "Payment account mapped.", variant: "success" });
    } catch (err) {
      setAcctError(err);
    }
  }

  function openEditModal(acct: PaymentAccountRead) {
    setEditing(acct);
    setEditName(acct.name);
    setEditMasked(acct.masked_label ?? "");
    setEditEffectiveTo(acct.effective_to ?? "");
    setEditActive(acct.is_active);
    setEditMethods(acct.method_allowlist as PaymentMethod[]);
    setEditError(null);
  }

  async function handleUpdateAccount(e: FormEvent) {
    e.preventDefault();
    if (!editing) return;
    setEditError(null);
    try {
      await updateAcctMutation.mutateAsync({
        accountId: editing.id,
        payload: {
          expected_version: editing.version,
          name: editName.trim(),
          masked_label: editMasked.trim() || null,
          method_allowlist: editMethods,
          effective_to: editEffectiveTo || null,
          is_active: editActive,
        },
      });
      setEditing(null);
      toast({ title: "Payment account updated.", variant: "success" });
    } catch (err) {
      setEditError(err);
    }
  }

  const glInitialized = Boolean(settings?.functional_currency);
  const canTryActivate =
    Boolean(settings && !settings.receipts_enabled) &&
    glInitialized &&
    activeMatchingAccounts.length > 0 &&
    activateConfirm === "ACTIVATE";

  return (
    <div className="min-w-0 space-y-6">
      <Breadcrumbs
        items={[
          { label: "Finance", href: "/finance" },
          { label: "Customer Receipts", href: "/finance/receipts" },
          { label: "Settings & Accounts" },
        ]}
      />

      <PageHeader
        title="Receipt Settings & Payment Accounts"
        description="Configure cash/bank GL account mappings and explicitly activate Customer Receipts (3D-3a). Activation is one-way and opt-in."
        actions={
          <Button
            type="button"
            className="min-h-[44px] sm:min-h-0"
            onClick={() => {
              setAcctError(null);
              setCreateOpen(true);
            }}
          >
            <Plus className="mr-1.5 h-4 w-4" aria-hidden="true" />
            Map Payment Account
          </Button>
        }
      />

      <PaymentsCaNotice />

      {settingsQuery.isLoading ? (
        <Skeleton className="h-44 w-full" />
      ) : settingsQuery.isError || !settings ? (
        <ErrorState
          message="Could not load receipt settings."
          onRetry={() => void settingsQuery.refetch()}
        />
      ) : (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="space-y-1">
                <CardTitle>Activation Status</CardTitle>
                <CardDescription>
                  Functional currency:{" "}
                  <span className="font-mono">
                    {settings.functional_currency ?? "Not initialized"}
                  </span>{" "}
                  · Supplier payments:{" "}
                  <span className="font-medium">
                    {settings.supplier_payments_enabled ? "Enabled" : "Disabled (3D-3b)"}
                  </span>
                </CardDescription>
              </div>
              <Badge variant={settings.receipts_enabled ? "success" : "warning"}>
                {settings.receipts_enabled ? "ACTIVE" : "DISABLED"}
              </Badge>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            {settings.receipts_enabled ? (
              <div className="grid gap-3 text-sm sm:grid-cols-3">
                <div className="rounded-lg border border-border bg-surface p-3">
                  <p className="text-xs text-muted-foreground">Activated At</p>
                  <p className="mt-1 font-mono text-xs">
                    {settings.receipts_activated_at ?? "—"}
                  </p>
                </div>
                <div className="rounded-lg border border-border bg-surface p-3">
                  <p className="text-xs text-muted-foreground">Self-Posting Policy</p>
                  <p className="mt-1 font-medium">
                    {settings.receipts_allow_self_post
                      ? "Self-posting allowed (audit warning)"
                      : "Maker-checker SoD enforced"}
                  </p>
                </div>
                <div className="rounded-lg border border-border bg-surface p-3">
                  <p className="text-xs text-muted-foreground">Customer Advance GL</p>
                  <p className="mt-1 text-sm font-medium">
                    {(() => {
                      const acctId = settings.receipts_default_advance_account_id;
                      if (!acctId) return "Default 2410 — Customer Advances";
                      const match = (glLiabilitiesQuery.data?.items ?? []).find(
                        (a) => a.id === acctId
                      );
                      if (match) return `${match.code} — ${match.name}`;
                      if (glLiabilitiesQuery.isLoading) return "Loading account…";
                      return canReadAccts
                        ? "Customer Advance account configured"
                        : "Configured (grant finance:accounts:read to view name)";
                    })()}
                  </p>
                </div>
              </div>
            ) : (
              <form className="space-y-4" onSubmit={(e) => void handleActivate(e)}>
                <div className="space-y-2 rounded-lg border border-border bg-surface p-3 text-sm">
                  <p className="font-medium">Activation Prerequisites</p>
                  <ul className="space-y-1 text-xs">
                    <li className="flex items-center gap-2">
                      <CheckCircle2
                        className={`h-4 w-4 ${glInitialized ? "text-success" : "text-muted-foreground"}`}
                        aria-hidden="true"
                      />
                      Finance GL initialized with functional currency
                    </li>
                    <li className="flex items-center gap-2">
                      <CheckCircle2
                        className={`h-4 w-4 ${activeMatchingAccounts.length > 0 ? "text-success" : "text-muted-foreground"}`}
                        aria-hidden="true"
                      />
                      At least one active cash/bank payment account matching{" "}
                      {settings.functional_currency ?? "functional currency"} (
                      {activeMatchingAccounts.length} mapped)
                    </li>
                    <li className="flex items-center gap-2">
                      <ShieldCheck className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
                      Server also blocks activation if 2410 has an unexplained GL balance or legacy
                      nonzero ar_invoices.amount_paid rows exist.
                    </li>
                  </ul>
                </div>

                <div className="grid gap-4 md:grid-cols-2">
                  <div className="space-y-1.5">
                    <Label htmlFor="advAcct">Customer Advance Liability Account (2410)</Label>
                    <Select
                      id="advAcct"
                      value={selectedAdvAcctId || default2410?.id || ""}
                      onChange={(e) => setSelectedAdvAcctId(e.target.value)}
                      className="min-h-[44px] sm:min-h-0"
                    >
                      <option value="">Auto-resolve system 2410 (customer_advances)</option>
                      {advanceCandidates.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.code} — {a.name}
                        </option>
                      ))}
                    </Select>
                  </div>

                  <div className="space-y-1.5">
                    <Label htmlFor="activateConfirm">Type ACTIVATE to confirm</Label>
                    <Input
                      id="activateConfirm"
                      value={activateConfirm}
                      onChange={(e) => setActivateConfirm(e.target.value)}
                      placeholder="ACTIVATE"
                      className="min-h-[44px] sm:min-h-0"
                    />
                  </div>
                </div>

                <label className="flex items-start gap-2.5 text-sm">
                  <input
                    type="checkbox"
                    checked={allowSelfPost}
                    onChange={(e) => setAllowSelfPost(e.target.checked)}
                    className="mt-1 h-4 w-4"
                  />
                  <span>
                    Allow self-posting (maker may also post their own receipt).{" "}
                    <span className="text-warning">
                      Audit warning: weakens maker-checker segregation of duties. Leave unchecked
                      for standard controls.
                    </span>
                  </span>
                </label>

                <PaymentsFeedback
                  error={activateError}
                  fallback="Could not activate customer receipts."
                />

                <Button
                  type="submit"
                  className="min-h-[44px] sm:min-h-0"
                  disabled={!canTryActivate || activateMutation.isPending}
                >
                  {activateMutation.isPending
                    ? "Activating..."
                    : "Activate Customer Receipts"}
                </Button>
              </form>
            )}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Mapped Cash & Bank Payment Accounts</CardTitle>
          <CardDescription>
            Each active cash or bank GL leaf account may be mapped once per organization.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {accountsQuery.isLoading ? (
            <Skeleton className="h-32 w-full" />
          ) : accountsQuery.isError ? (
            <ErrorState
              message="Could not load payment accounts."
              onRetry={() => void accountsQuery.refetch()}
            />
          ) : accounts.length === 0 ? (
            <EmptyState
              title="No payment accounts mapped"
              description="Map at least one active cash or bank GL account before activating customer receipts."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-border text-xs uppercase text-muted-foreground">
                  <tr>
                    <th className="py-2 pr-3">Code</th>
                    <th className="py-2 pr-3">Name</th>
                    <th className="py-2 pr-3">Kind</th>
                    <th className="py-2 pr-3">Methods</th>
                    <th className="py-2 pr-3">Effective</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {accounts.map((acct) => (
                    <tr key={acct.id}>
                      <td className="py-2.5 pr-3 font-mono font-medium">{acct.code}</td>
                      <td className="py-2.5 pr-3">
                        <p>{acct.name}</p>
                        {acct.masked_label ? (
                          <p className="text-xs text-muted-foreground">{acct.masked_label}</p>
                        ) : null}
                      </td>
                      <td className="py-2.5 pr-3 capitalize">{acct.account_kind}</td>
                      <td className="py-2.5 pr-3 text-xs">
                        {acct.method_allowlist.map(paymentMethodLabel).join(", ")}
                      </td>
                      <td className="py-2.5 pr-3 font-mono text-xs">
                        {acct.effective_from} → {acct.effective_to ?? "open"}
                      </td>
                      <td className="py-2.5 pr-3">
                        <Badge variant={acct.is_active ? "success" : "secondary"}>
                          {acct.is_active ? "ACTIVE" : "INACTIVE"}
                        </Badge>
                      </td>
                      <td className="py-2.5 text-right">
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          className="min-h-[44px] sm:min-h-0"
                          onClick={() => openEditModal(acct)}
                        >
                          <Edit2 className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                          Edit
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Map Cash or Bank Payment Account"
      >
        <form className="space-y-4" onSubmit={(e) => void handleCreateAccount(e)}>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1">
              <Label htmlFor="paKind">Account Kind</Label>
              <Select
                id="paKind"
                value={acctKind}
                onChange={(e) => handleKindChange(e.target.value as PaymentAccountKind)}
                className="min-h-[44px] sm:min-h-0"
              >
                <option value="bank">Bank</option>
                <option value="cash">Cash</option>
              </Select>
            </div>
            <div className="space-y-1">
              <Label htmlFor="paCode">Code</Label>
              <Input
                id="paCode"
                required
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder={acctKind === "cash" ? "PETTY-01" : "HDFC-01"}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
          </div>
          <div className="space-y-1">
            <Label htmlFor="paName">Display Name</Label>
            <Input
              id="paName"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Operating Bank Account"
              className="min-h-[44px] sm:min-h-0"
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="paGl">GL Asset Leaf Account</Label>
            <Select
              id="paGl"
              required
              value={glAcctId}
              onChange={(e) => setGlAcctId(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            >
              <option value="">Select GL account…</option>
              {(glAssetsQuery.data?.items ?? []).map((a) => (
                <option key={a.id} value={a.id}>
                  {a.code} — {a.name}
                </option>
              ))}
            </Select>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1">
              <Label htmlFor="paMasked">Masked Label (optional)</Label>
              <Input
                id="paMasked"
                value={maskedLabel}
                onChange={(e) => setMaskedLabel(e.target.value)}
                placeholder="****1234"
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="paFrom">Effective From</Label>
              <Input
                id="paFrom"
                type="date"
                required
                value={effectiveFrom}
                onChange={(e) => setEffectiveFrom(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
          </div>
          <div className="space-y-1">
            <Label htmlFor="paTo">Effective To (optional)</Label>
            <Input
              id="paTo"
              type="date"
              value={effectiveTo}
              onChange={(e) => setEffectiveTo(e.target.value)}
              className="min-h-[44px] sm:min-h-0"
            />
          </div>
          <div className="space-y-1.5">
            <Label>Allowed Payment Methods</Label>
            <div className="flex flex-wrap gap-3 text-sm">
              {allowedMethodsForKind.map((m) => (
                <label key={m.value} className="flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={selectedMethods.includes(m.value)}
                    onChange={() =>
                      toggleMethod(selectedMethods, m.value, setSelectedMethods)
                    }
                  />
                  {m.label}
                </label>
              ))}
            </div>
          </div>
          <PaymentsFeedback error={acctError} fallback="Could not map payment account." />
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
              disabled={createAcctMutation.isPending}
            >
              {createAcctMutation.isPending ? "Saving..." : "Save Mapping"}
            </Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(editing)}
        onClose={() => setEditing(null)}
        title={editing ? `Edit ${editing.code}` : "Edit Payment Account"}
      >
        {editing ? (
          <form className="space-y-4" onSubmit={(e) => void handleUpdateAccount(e)}>
            <div className="space-y-1">
              <Label htmlFor="edName">Display Name</Label>
              <Input
                id="edName"
                required
                value={editName}
                onChange={(e) => setEditName(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1">
                <Label htmlFor="edMasked">Masked Label</Label>
                <Input
                  id="edMasked"
                  value={editMasked}
                  onChange={(e) => setEditMasked(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="edTo">Effective To</Label>
                <Input
                  id="edTo"
                  type="date"
                  value={editEffectiveTo}
                  onChange={(e) => setEditEffectiveTo(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
            </div>
            <div className="space-y-1.5">
              <Label>Allowed Payment Methods</Label>
              <div className="flex flex-wrap gap-3 text-sm">
                {PAYMENT_METHOD_OPTIONS.filter((opt) =>
                  editing.account_kind === "cash" ? !opt.isBank : opt.isBank
                ).map((m) => (
                  <label key={m.value} className="flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={editMethods.includes(m.value)}
                      onChange={() =>
                        toggleMethod(editMethods, m.value, setEditMethods)
                      }
                    />
                    {m.label}
                  </label>
                ))}
              </div>
            </div>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={editActive}
                onChange={(e) => setEditActive(e.target.checked)}
              />
              Active
            </label>
            <PaymentsFeedback error={editError} fallback="Could not update payment account." />
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                className="min-h-[44px] sm:min-h-0"
                onClick={() => setEditing(null)}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                className="min-h-[44px] sm:min-h-0"
                disabled={updateAcctMutation.isPending}
              >
                {updateAcctMutation.isPending ? "Saving..." : "Save Changes"}
              </Button>
            </div>
          </form>
        ) : null}
      </Modal>
    </div>
  );
}
