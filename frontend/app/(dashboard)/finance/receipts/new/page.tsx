"use client";

import { AlertTriangle, Save } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState, type FormEvent } from "react";

import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import {
  BANK_PAYMENT_METHODS,
  PaymentsCaNotice,
  PaymentsFeedback,
  RECEIPTS_PERMS,
  computeAllocationSummary,
  paymentMethodLabel,
} from "@/components/finance/payments-helpers";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAllCrmAccounts } from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import {
  useArOpenItems,
  useCreateReceipt,
  usePaymentAccounts,
  useReceipts,
  useReceiptsSettings,
} from "@/hooks/use-payments";
import { toast } from "@/stores/toast-store";
import type { PaymentMethod } from "@/types/payments";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export default function NewCustomerReceiptPage() {
  return (
    <FinanceRouteGuard permission={RECEIPTS_PERMS.CREATE} title="New Customer Receipt">
      <Suspense fallback={<Skeleton className="h-64 w-full" />}>
        <NewReceiptContent />
      </Suspense>
    </FinanceRouteGuard>
  );
}

function NewReceiptContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const initialCustomerId = searchParams.get("crm_account_id") ?? "";
  const initialInvoiceId = searchParams.get("invoice_id") ?? "";

  const { hasPermission } = useAuth();
  const canReadCustomers = hasPermission("crm:accounts:read");
  const canReadReceipts = hasPermission(RECEIPTS_PERMS.READ);

  const settingsQuery = useReceiptsSettings(canReadReceipts);
  const accountsQuery = usePaymentAccounts(true, canReadReceipts);
  const customersQuery = useAllCrmAccounts({}, canReadCustomers);

  const [crmAccountId, setCrmAccountId] = useState(initialCustomerId);
  const [paymentAccountId, setPaymentAccountId] = useState("");
  const [effectiveDate, setEffectiveDate] = useState(todayIso());
  const [method, setMethod] = useState<PaymentMethod>("bank_transfer");
  const [grossAmount, setGrossAmount] = useState("");
  const [rawReference, setRawReference] = useState("");
  const [canonicalTxId, setCanonicalTxId] = useState("");
  const [cashVoucherNo, setCashVoucherNo] = useState("");
  const [evidenceRef, setEvidenceRef] = useState("");
  const [memo, setMemo] = useState("");
  const [allocInputs, setAllocInputs] = useState<Record<string, string>>({});
  const [actionError, setActionError] = useState<unknown>(null);

  const createMutation = useCreateReceipt();
  const createIntent = useIdempotencyIntent();

  const openItemsQuery = useArOpenItems(
    effectiveDate,
    crmAccountId,
    false,
    Boolean(canReadReceipts && crmAccountId && effectiveDate)
  );

  // Best-effort duplicate reference check for operator warning (server remains authoritative)
  const dupSearchRef = (
    BANK_PAYMENT_METHODS.has(method) ? canonicalTxId : cashVoucherNo
  ).trim();
  const dupQuery = useReceipts(
    { q: dupSearchRef, limit: 5 },
    Boolean(canReadReceipts && dupSearchRef.length >= 3)
  );
  const dupWarning =
    dupSearchRef.length >= 3 && (dupQuery.data?.items ?? []).length > 0;

  const activeAccounts = useMemo(
    () => accountsQuery.data?.items ?? [],
    [accountsQuery.data?.items]
  );
  const selectedAccount = activeAccounts.find((a) => a.id === paymentAccountId);
  const methodOptions = (selectedAccount?.method_allowlist ?? [
    "bank_transfer",
    "upi",
    "card",
    "cheque",
    "cash",
  ]) as PaymentMethod[];

  const openItems = openItemsQuery.data?.items ?? [];
  const activeAllocations = openItems
    .filter((item) => (allocInputs[item.invoice_id] ?? "").trim() !== "")
    .map((item) => ({
      invoice_id: item.invoice_id,
      amount: (allocInputs[item.invoice_id] ?? "").trim(),
      maxAmount: item.outstanding_amount,
      settlement_version: item.settlement_version,
    }));

  const summary = computeAllocationSummary(grossAmount, activeAllocations);
  const isBank = BANK_PAYMENT_METHODS.has(method);
  const canSubmit =
    Boolean(crmAccountId && paymentAccountId && effectiveDate) &&
    !summary.hasInvalid &&
    !summary.hasOverAllocation &&
    !summary.hasLineOverInvoice &&
    (isBank ? Boolean(canonicalTxId.trim()) : Boolean(cashVoucherNo.trim()));

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    if (!canSubmit) return;
    setActionError(null);
    try {
      const created = await createIntent.runOnce(async (key) =>
        createMutation.mutateAsync({
          payload: {
            crm_account_id: crmAccountId,
            payment_account_id: paymentAccountId,
            effective_date: effectiveDate,
            method,
            gross_amount: grossAmount.trim(),
            raw_reference: rawReference.trim() || null,
            canonical_transaction_id: isBank ? canonicalTxId.trim() : null,
            cash_voucher_no: !isBank ? cashVoucherNo.trim() : null,
            evidence_ref: evidenceRef.trim() || null,
            memo: memo.trim() || null,
            initial_allocations: activeAllocations.map((a) => ({
              invoice_id: a.invoice_id,
              amount: a.amount,
              expected_settlement_version: a.settlement_version,
            })),
          },
          idempotencyKey: key,
        })
      );
      if (created) {
        toast({ title: "Receipt draft created.", variant: "success" });
        router.push(`/finance/receipts/${created.id}`);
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
          { label: "Customer Receipts", href: "/finance/receipts" },
          { label: "New Receipt" },
        ]}
      />

      <PageHeader
        title="New Customer Receipt"
        description="Save a receipt draft. Drafts reserve no invoices, assign no receipt number, and post no GL entry until independently reviewed and posted."
      />

      <PaymentsCaNotice />

      {settingsQuery.data && !settingsQuery.data.receipts_enabled ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-danger/40 bg-danger/10 p-3 text-sm text-danger">
          <p>Customer receipts are not activated for this organization yet.</p>
          <Link href="/finance/receipts/settings">
            <Button type="button" size="sm" variant="outline" className="min-h-[44px] sm:min-h-0">
              Open Receipt Settings
            </Button>
          </Link>
        </div>
      ) : null}

      <PaymentsFeedback
        error={actionError}
        fallback="Could not create customer receipt draft."
      />

      <form className="space-y-6" onSubmit={(e) => void handleSave(e)}>
        <Card>
          <CardHeader>
            <CardTitle>Receipt Details</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid gap-4 md:grid-cols-2">
              <div className="space-y-1">
                <Label htmlFor="rcptCustomer">Customer</Label>
                <Select
                  id="rcptCustomer"
                  required
                  value={crmAccountId}
                  onChange={(e) => {
                    setCrmAccountId(e.target.value);
                    setAllocInputs({});
                  }}
                  className="min-h-[44px] sm:min-h-0"
                >
                  <option value="">Select customer…</option>
                  {(customersQuery.data?.items ?? []).map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </Select>
              </div>

              <div className="space-y-1">
                <Label htmlFor="rcptAccount">Cash / Bank Payment Account</Label>
                <Select
                  id="rcptAccount"
                  required
                  value={paymentAccountId}
                  onChange={(e) => {
                    const nextId = e.target.value;
                    setPaymentAccountId(nextId);
                    const acct = activeAccounts.find((a) => a.id === nextId);
                    if (acct && acct.method_allowlist.length > 0) {
                      setMethod(acct.method_allowlist[0] as PaymentMethod);
                    }
                  }}
                  className="min-h-[44px] sm:min-h-0"
                >
                  <option value="">Select payment account…</option>
                  {activeAccounts.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.code} — {a.name} ({a.currency})
                    </option>
                  ))}
                </Select>
              </div>

              <div className="space-y-1">
                <Label htmlFor="rcptMethod">Method</Label>
                <Select
                  id="rcptMethod"
                  value={method}
                  onChange={(e) => setMethod(e.target.value as PaymentMethod)}
                  className="min-h-[44px] sm:min-h-0"
                >
                  {methodOptions.map((m) => (
                    <option key={m} value={m}>
                      {paymentMethodLabel(m)}
                    </option>
                  ))}
                </Select>
              </div>

              <div className="space-y-1">
                <Label htmlFor="rcptDate">Effective Date</Label>
                <Input
                  id="rcptDate"
                  type="date"
                  required
                  value={effectiveDate}
                  onChange={(e) => setEffectiveDate(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>

              <div className="space-y-1">
                <Label htmlFor="rcptAmount">Gross Receipt Amount</Label>
                <Input
                  id="rcptAmount"
                  required
                  inputMode="decimal"
                  placeholder="0.00"
                  value={grossAmount}
                  onChange={(e) => setGrossAmount(e.target.value)}
                  className="min-h-[44px] font-mono tabular-nums sm:min-h-0"
                />
              </div>

              {isBank ? (
                <div className="space-y-1">
                  <Label htmlFor="rcptCanonTx">
                    Bank Transaction ID (case & leading zeros preserved)
                  </Label>
                  <Input
                    id="rcptCanonTx"
                    required
                    value={canonicalTxId}
                    onChange={(e) => setCanonicalTxId(e.target.value)}
                    placeholder="UTR-0012345"
                    className="min-h-[44px] font-mono sm:min-h-0"
                  />
                </div>
              ) : (
                <div className="space-y-1">
                  <Label htmlFor="rcptVoucher">Cash Voucher Number</Label>
                  <Input
                    id="rcptVoucher"
                    required
                    value={cashVoucherNo}
                    onChange={(e) => setCashVoucherNo(e.target.value)}
                    placeholder="CV-0001"
                    className="min-h-[44px] font-mono sm:min-h-0"
                  />
                </div>
              )}

              <div className="space-y-1">
                <Label htmlFor="rcptRawRef">External Reference (optional)</Label>
                <Input
                  id="rcptRawRef"
                  value={rawReference}
                  onChange={(e) => setRawReference(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>

              <div className="space-y-1">
                <Label htmlFor="rcptEvidence">Evidence Reference (optional)</Label>
                <Input
                  id="rcptEvidence"
                  value={evidenceRef}
                  onChange={(e) => setEvidenceRef(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
            </div>

            {dupWarning ? (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-lg border border-warning/50 bg-warning/10 p-3 text-xs text-foreground"
              >
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden="true" />
                <span>
                  Potential duplicate reference detected ({dupQuery.data?.items.length ?? 0}{" "}
                  existing receipt(s) matched &ldquo;{dupSearchRef}&rdquo;). Hard bank movement
                  duplicates cannot be posted even after reversal.
                </span>
              </div>
            ) : null}

            <div className="space-y-1">
              <Label htmlFor="rcptMemo">Memo (optional)</Label>
              <Input
                id="rcptMemo"
                value={memo}
                onChange={(e) => setMemo(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Invoice Allocations (optional — leave blank to hold as advance)</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {!crmAccountId ? (
              <p className="text-sm text-muted-foreground">
                Select a customer to load open AR invoices.
              </p>
            ) : openItemsQuery.isLoading ? (
              <Skeleton className="h-28 w-full" />
            ) : openItems.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                No open AR invoices as of {effectiveDate}. The entire receipt will be held as a
                Customer Advance (2410).
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-border text-xs uppercase text-muted-foreground">
                    <tr>
                      <th className="py-2 pr-3">Invoice</th>
                      <th className="py-2 pr-3">Due</th>
                      <th className="py-2 pr-3 text-right">Outstanding</th>
                      <th className="py-2 pr-3 text-right">Allocate</th>
                      <th className="py-2 text-right">Quick Fill</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {openItems.map((inv) => {
                      const highlighted = inv.invoice_id === initialInvoiceId;
                      return (
                        <tr
                          key={inv.invoice_id}
                          className={highlighted ? "bg-primary/5" : undefined}
                        >
                          <td className="py-2 pr-3 font-mono">
                            {inv.invoice_number ?? inv.invoice_id.slice(0, 8)}
                          </td>
                          <td className="py-2 pr-3 font-mono text-xs">{inv.due_date}</td>
                          <td className="py-2 pr-3 text-right font-mono tabular-nums">
                            {inv.currency} {inv.outstanding_amount}
                          </td>
                          <td className="py-2 pr-3 text-right">
                            <Input
                              aria-label={`Allocate to ${inv.invoice_number ?? inv.invoice_id}`}
                              inputMode="decimal"
                              placeholder="0.00"
                              value={allocInputs[inv.invoice_id] ?? ""}
                              onChange={(e) =>
                                setAllocInputs((prev) => ({
                                  ...prev,
                                  [inv.invoice_id]: e.target.value,
                                }))
                              }
                              className="ml-auto min-h-[44px] w-32 text-right font-mono tabular-nums sm:min-h-0"
                            />
                          </td>
                          <td className="py-2 text-right">
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              className="min-h-[44px] sm:min-h-0"
                              onClick={() =>
                                setAllocInputs((prev) => ({
                                  ...prev,
                                  [inv.invoice_id]: inv.outstanding_amount,
                                }))
                              }
                            >
                              Full
                            </Button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            <div className="grid gap-3 rounded-lg border border-border bg-surface p-3 text-sm sm:grid-cols-3">
              <div>
                <p className="text-xs text-muted-foreground">Total Allocated (preview)</p>
                <p className="font-mono font-semibold tabular-nums">
                  {summary.formattedAllocated}
                </p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Unallocated Advance (2410)</p>
                <p className="font-mono font-semibold tabular-nums">
                  {summary.formattedAdvance ?? "—"}
                </p>
              </div>
              <div className="text-xs text-muted-foreground">
                Server totals remain authoritative upon posting.
              </div>
            </div>

            {summary.hasOverAllocation ? (
              <p role="alert" className="text-xs font-medium text-danger">
                Total allocated exceeds gross receipt amount.
              </p>
            ) : null}
            {summary.hasLineOverInvoice ? (
              <p role="alert" className="text-xs font-medium text-danger">
                One or more allocations exceed the invoice&rsquo;s remaining open balance.
              </p>
            ) : null}
          </CardContent>
        </Card>

        <div className="flex flex-wrap justify-end gap-2">
          <Link href="/finance/receipts">
            <Button type="button" variant="outline" className="min-h-[44px] sm:min-h-0">
              Cancel
            </Button>
          </Link>
          <Button
            type="submit"
            className="min-h-[44px] sm:min-h-0"
            disabled={!canSubmit || createMutation.isPending}
          >
            <Save className="mr-1.5 h-4 w-4" aria-hidden="true" />
            {createMutation.isPending ? "Saving..." : "Save Draft"}
          </Button>
        </div>
      </form>
    </div>
  );
}
