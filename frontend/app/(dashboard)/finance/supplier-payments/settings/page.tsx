"use client";

import { CheckCircle2, Edit2, Plus, ShieldCheck } from "lucide-react";
import { useState, type FormEvent } from "react";

import { FINANCE_PERMS } from "@/components/finance/finance-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import {
  PAYMENT_METHOD_OPTIONS,
  paymentMethodLabel,
} from "@/components/finance/payments-helpers";
import {
  SUPPLIER_PAYMENTS_PERMS,
  SupplierPaymentsCaNotice,
  SupplierPaymentsFeedback,
} from "@/components/finance/supplier-payments-helpers";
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
  useCreatePaymentAccount,
  usePaymentAccounts,
  useUpdatePaymentAccount,
} from "@/hooks/use-payments";
import {
  useActivateSupplierPayments,
  useSupplierPaymentsSettings,
} from "@/hooks/use-supplier-payments";
import { toast } from "@/stores/toast-store";
import type {
  PaymentAccountKind,
  PaymentAccountRead,
  PaymentMethod,
} from "@/types/payments";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export default function SupplierPaymentSettingsPage() {
  return (
    <FinanceRouteGuard
      permission={SUPPLIER_PAYMENTS_PERMS.MANAGE_SETTINGS}
      title="Supplier Payment Settings & Accounts"
    >
      <SupplierPaymentSettingsContent />
    </FinanceRouteGuard>
  );
}

function SupplierPaymentSettingsContent() {
  const { hasPermission } = useAuth();
  const canReadAccts = hasPermission(FINANCE_PERMS.ACCOUNTS_READ);

  const settingsQuery = useSupplierPaymentsSettings(true);
  const accountsQuery = usePaymentAccounts(undefined, true);
  const glAssetsQuery = useAllFinanceAccounts(
    { account_type: "asset", is_group: false, is_active: true },
    canReadAccts
  );

  const activateMutation = useActivateSupplierPayments();
  const createAcctMutation = useCreatePaymentAccount();
  const updateAcctMutation = useUpdatePaymentAccount();
  const activateIntent = useIdempotencyIntent();
  const createAcctIntent = useIdempotencyIntent();

  const settings = settingsQuery.data;
  const accounts = accountsQuery.data?.items ?? [];
  const activeMatchingAccounts = accounts.filter(
    (a) =>
      a.is_active &&
      (!settings?.functional_currency ||
        a.currency === settings.functional_currency)
  );
  const advanceCandidates = (glAssetsQuery.data?.items ?? []).filter(
    (a) =>
      !a.is_contra &&
      a.account_subtype !== "accounts_receivable" &&
      a.account_subtype !== "inventory" &&
      a.account_subtype !== "inventory_in_transit" &&
      a.account_subtype !== "input_cgst" &&
      a.account_subtype !== "input_sgst" &&
      a.account_subtype !== "input_igst" &&
      a.account_subtype !== "cash" &&
      a.account_subtype !== "bank"
  );
  const default1410 = advanceCandidates.find(
    (a) => a.account_subtype === "supplier_advances"
  );

  function resolveGlLabel(acctId: string | null): string {
    if (!acctId) return "Default 1410 — Supplier Advances";
    const found = (glAssetsQuery.data?.items ?? []).find((a) => a.id === acctId);
    if (found) return `${found.code} — ${found.name}`;
    if (glAssetsQuery.isLoading) return "Loading account…";
    return canReadAccts
      ? "Supplier Advance account configured"
      : "Configured (grant finance:accounts:read to view name)";
  }

  // Activation form state (one-way opt-in; never auto-activates)
  const [selectedAdvAcctId, setSelectedAdvAcctId] = useState("");
  const [allowSelfPost, setAllowSelfPost] = useState(false);
  const [activateConfirm, setActivateConfirm] = useState("");
  const [activateError, setActivateError] = useState<unknown>(null);

  // Create payment account modal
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
              selectedAdvAcctId || default1410?.id || null,
            allow_self_post: allowSelfPost,
          },
          idempotencyKey: key,
        });
      });
      setActivateConfirm("");
      toast({ title: "Supplier payments activated.", variant: "success" });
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
    Boolean(settings && !settings.supplier_payments_enabled) &&
    glInitialized &&
    activeMatchingAccounts.length > 0 &&
    activateConfirm === "ACTIVATE";

  return (
    <div className="min-w-0 space-y-6">
      <Breadcrumbs
        items={[
          { label: "Finance", href: "/finance" },
          { label: "Supplier Payments", href: "/finance/supplier-payments" },
          { label: "Settings & Accounts" },
        ]}
      />

      <PageHeader
        title="Supplier Payment Settings & Accounts"
        description="Configure shared cash/bank GL account mappings and explicitly activate Supplier Payments (3D-3b). Activation is one-way, opt-in, and independent of Customer Receipts."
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

      <SupplierPaymentsCaNotice />

      {settingsQuery.isLoading ? (
        <Skeleton className="h-44 w-full" />
      ) : settingsQuery.isError || !settings ? (
        <ErrorState
          message="Could not load supplier payment settings."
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
                  · Customer receipts:{" "}
                  <span className="font-medium">
                    {settings.receipts_enabled ? "Enabled" : "Disabled"}
                  </span>
                </CardDescription>
              </div>
              <Badge
                variant={
                  settings.supplier_payments_enabled ? "success" : "warning"
                }
              >
                {settings.supplier_payments_enabled ? "ACTIVE" : "DISABLED"}
              </Badge>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            {settings.supplier_payments_enabled ? (
              <div className="space-y-3">
                <div className="grid gap-3 text-sm sm:grid-cols-3">
                  <div className="rounded-lg border border-border bg-surface p-3">
                    <p className="text-xs text-muted-foreground">Activated At</p>
                    <p className="mt-1 font-mono text-xs">
                      {settings.supplier_payments_activated_at ?? "—"}
                    </p>
                  </div>
                  <div className="rounded-lg border border-border bg-surface p-3">
                    <p className="text-xs text-muted-foreground">
                      Self-Posting Policy (read-only)
                    </p>
                    <p className="mt-1 font-medium">
                      {settings.supplier_payments_allow_self_post
                        ? "Self-posting allowed (audit warning)"
                        : "Maker-checker SoD enforced"}
                    </p>
                  </div>
                  <div className="rounded-lg border border-border bg-surface p-3">
                    <p className="text-xs text-muted-foreground">
                      Supplier Advance GL
                    </p>
                    <p className="mt-1 text-sm font-medium">
                      {resolveGlLabel(
                        settings.supplier_payments_default_advance_account_id
                      )}
                    </p>
                  </div>
                </div>
                <p className="text-xs text-muted-foreground">
                  Post-activation updates to self-posting policy are not exposed
                  by the backend API; this setting is frozen at activation time.
                </p>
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
                      <ShieldCheck
                        className="h-4 w-4 text-muted-foreground"
                        aria-hidden="true"
                      />
                      Server also blocks activation if 1410 has an unexplained GL
                      balance or legacy nonzero ap_bills.amount_paid rows exist.
                    </li>
                  </ul>
                </div>

                <div className="grid gap-4 md:grid-cols-2">
                  <div className="space-y-1.5">
                    <Label htmlFor="spAdvAcct">
                      Supplier Advance Asset Account (1410)
                    </Label>
                    <Select
                      id="spAdvAcct"
                      value={selectedAdvAcctId || default1410?.id || ""}
                      onChange={(e) => setSelectedAdvAcctId(e.target.value)}
                      className="min-h-[44px] sm:min-h-0"
                    >
                      <option value="">
                        Auto-resolve system 1410 (supplier_advances)
                      </option>
                      {advanceCandidates.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.code} — {a.name}
                        </option>
                      ))}
                    </Select>
                  </div>

                  <div className="space-y-1.5">
                    <Label htmlFor="spActConfirm">
                      Type <code>ACTIVATE</code> to confirm one-way activation
                    </Label>
                    <Input
                      id="spActConfirm"
                      value={activateConfirm}
                      onChange={(e) => setActivateConfirm(e.target.value)}
                      placeholder="ACTIVATE"
                      className="min-h-[44px] font-mono sm:min-h-0"
                    />
                  </div>
                </div>

                <label className="flex items-start gap-2 rounded-lg border border-border bg-surface p-3 text-sm">
                  <input
                    type="checkbox"
                    className="mt-1 h-4 w-4"
                    checked={allowSelfPost}
                    onChange={(e) => setAllowSelfPost(e.target.checked)}
                  />
                  <span>
                    <strong className="font-medium">
                      Allow self-posting at activation
                    </strong>{" "}
                    — weakens maker-checker separation of duties (fixed after
                    activation; default is disabled).
                  </span>
                </label>

                <SupplierPaymentsFeedback
                  error={activateError}
                  fallback="Could not activate supplier payments."
                />

                <div className="flex justify-end">
                  <Button
                    type="submit"
                    disabled={!canTryActivate || activateMutation.isPending}
                    className="min-h-[44px] sm:min-h-0"
                  >
                    {activateMutation.isPending
                      ? "Activating..."
                      : "Activate Supplier Payments"}
                  </Button>
                </div>
              </form>
            )}
          </CardContent>
        </Card>
      )}

      {/* Shared Payment Accounts */}
      <Card>
        <CardHeader>
          <CardTitle>Shared Payment Accounts (Cash &amp; Bank)</CardTitle>
          <CardDescription>
            Shared with Customer Receipts. Permanent cross-direction bank UTR
            uniqueness applies to every physical account root.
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
              description="Map at least one active cash or bank GL leaf account before activating supplier payments."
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
                    <th className="py-2 pr-3">Currency</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {accounts.map((acct) => (
                    <tr key={acct.id}>
                      <td className="py-2 pr-3 font-mono">{acct.code}</td>
                      <td className="py-2 pr-3">{acct.name}</td>
                      <td className="py-2 pr-3 uppercase text-xs">
                        {acct.account_kind}
                      </td>
                      <td className="py-2 pr-3 text-xs">
                        {acct.method_allowlist.map(paymentMethodLabel).join(", ")}
                      </td>
                      <td className="py-2 pr-3 font-mono text-xs">
                        {acct.currency}
                      </td>
                      <td className="py-2 pr-3">
                        <Badge variant={acct.is_active ? "success" : "secondary"}>
                          {acct.is_active ? "ACTIVE" : "INACTIVE"}
                        </Badge>
                      </td>
                      <td className="py-2 text-right">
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

      {/* Map Payment Account Modal */}
      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Map Payment Account"
      >
        <form
          className="space-y-4"
          onSubmit={(e) => void handleCreateAccount(e)}
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1">
              <Label htmlFor="spPaKind">Kind</Label>
              <Select
                id="spPaKind"
                value={acctKind}
                onChange={(e) =>
                  handleKindChange(e.target.value as PaymentAccountKind)
                }
                className="min-h-[44px] sm:min-h-0"
              >
                <option value="bank">Bank</option>
                <option value="cash">Cash</option>
              </Select>
            </div>
            <div className="space-y-1">
              <Label htmlFor="spPaGl">GL Account Leaf</Label>
              <Select
                id="spPaGl"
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
            <div className="space-y-1">
              <Label htmlFor="spPaCode">Code</Label>
              <Input
                id="spPaCode"
                required
                value={code}
                onChange={(e) => setCode(e.target.value)}
                className="min-h-[44px] font-mono sm:min-h-0"
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="spPaName">Name</Label>
              <Input
                id="spPaName"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="spPaMasked">Masked Label (optional)</Label>
              <Input
                id="spPaMasked"
                value={maskedLabel}
                onChange={(e) => setMaskedLabel(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="spPaFrom">Effective From</Label>
              <Input
                id="spPaFrom"
                type="date"
                required
                value={effectiveFrom}
                onChange={(e) => setEffectiveFrom(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
          </div>
          <div className="space-y-1">
            <p className="text-xs font-medium">Allowed Methods</p>
            <div className="flex flex-wrap gap-3 text-xs">
              {allowedMethodsForKind.map((opt) => (
                <label key={opt.value} className="flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={selectedMethods.includes(opt.value)}
                    onChange={() =>
                      toggleMethod(
                        selectedMethods,
                        opt.value,
                        setSelectedMethods
                      )
                    }
                  />
                  {opt.label}
                </label>
              ))}
            </div>
          </div>
          <SupplierPaymentsFeedback
            error={acctError}
            fallback="Could not map payment account."
          />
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
              disabled={createAcctMutation.isPending || !glAcctId}
              className="min-h-[44px] sm:min-h-0"
            >
              Save Mapping
            </Button>
          </div>
        </form>
      </Modal>

      {/* Edit Payment Account Modal */}
      <Modal
        open={Boolean(editing)}
        onClose={() => setEditing(null)}
        title="Edit Payment Account"
      >
        {editing ? (
          <form
            className="space-y-4"
            onSubmit={(e) => void handleUpdateAccount(e)}
          >
            <div className="space-y-1">
              <Label htmlFor="spEditName">Name</Label>
              <Input
                id="spEditName"
                required
                value={editName}
                onChange={(e) => setEditName(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="spEditMasked">Masked Label</Label>
              <Input
                id="spEditMasked"
                value={editMasked}
                onChange={(e) => setEditMasked(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="spEditTo">Effective To (optional)</Label>
              <Input
                id="spEditTo"
                type="date"
                value={editEffectiveTo}
                onChange={(e) => setEditEffectiveTo(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={editActive}
                onChange={(e) => setEditActive(e.target.checked)}
              />
              Active
            </label>
            <SupplierPaymentsFeedback
              error={editError}
              fallback="Could not update payment account."
            />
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
                disabled={updateAcctMutation.isPending}
                className="min-h-[44px] sm:min-h-0"
              >
                Save Changes
              </Button>
            </div>
          </form>
        ) : null}
      </Modal>
    </div>
  );
}
