"use client";

import { AlertTriangle, Save } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useRef, useState, type FormEvent } from "react";

import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import {
  BANK_PAYMENT_METHODS,
  paymentMethodLabel,
} from "@/components/finance/payments-helpers";
import {
  SUPPLIER_PAYMENTS_PERMS,
  SupplierPaymentsCaNotice,
  SupplierPaymentsFeedback,
  computeSupplierAllocationSummary,
} from "@/components/finance/supplier-payments-helpers";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAllSuppliers } from "@/hooks/use-ap";
import { useAuth } from "@/hooks/use-auth";
import { usePaymentAccounts } from "@/hooks/use-payments";
import {
  useApOpenItems,
  useCreateSupplierPayment,
  useSupplierPayments,
  useSupplierPaymentsSettings,
} from "@/hooks/use-supplier-payments";
import { toast } from "@/stores/toast-store";
import type { PaymentMethod } from "@/types/payments";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export default function NewSupplierPaymentPage() {
  return (
    <FinanceRouteGuard
      permission={SUPPLIER_PAYMENTS_PERMS.CREATE}
      title="New Supplier Payment"
    >
      <Suspense fallback={<Skeleton className="h-64 w-full" />}>
        <NewSupplierPaymentContent />
      </Suspense>
    </FinanceRouteGuard>
  );
}

function NewSupplierPaymentContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const initialSupplierId = searchParams.get("supplier_id") ?? "";
  const initialBillId = searchParams.get("bill_id") ?? "";

  const { hasPermission } = useAuth();
  const canReadSuppliers = hasPermission("procurement:suppliers:read");
  const canReadPayments = hasPermission(SUPPLIER_PAYMENTS_PERMS.READ);

  const settingsQuery = useSupplierPaymentsSettings(canReadPayments);
  const accountsQuery = usePaymentAccounts(true, canReadPayments);
  const suppliersQuery = useAllSuppliers({}, canReadSuppliers);

  const [supplierId, setSupplierId] = useState(initialSupplierId);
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

  const createMutation = useCreateSupplierPayment();
  const createIntent = useIdempotencyIntent();
  const submittingRef = useRef(false);

  const openItemsQuery = useApOpenItems(
    effectiveDate,
    supplierId,
    false,
    Boolean(canReadPayments && supplierId && effectiveDate)
  );

  const dupSearchRef = (
    BANK_PAYMENT_METHODS.has(method) ? canonicalTxId : cashVoucherNo
  ).trim();
  const dupQuery = useSupplierPayments(
    { q: dupSearchRef, limit: 5 },
    Boolean(canReadPayments && dupSearchRef.length >= 3)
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
    .filter((item) => (allocInputs[item.bill_id] ?? "").trim() !== "")
    .map((item) => ({
      bill_id: item.bill_id,
      amount: (allocInputs[item.bill_id] ?? "").trim(),
      maxAmount: item.outstanding_amount,
      settlement_version: item.settlement_version,
    }));

  const summary = computeSupplierAllocationSummary(
    grossAmount,
    activeAllocations
  );
  const isBankMethod = BANK_PAYMENT_METHODS.has(method);
  const currency =
    selectedAccount?.currency ??
    settingsQuery.data?.functional_currency ??
    "INR";

  function handleAccountChange(nextAcctId: string) {
    setPaymentAccountId(nextAcctId);
    const nextAcct = activeAccounts.find((a) => a.id === nextAcctId);
    if (nextAcct && !nextAcct.method_allowlist.includes(method)) {
      const first = nextAcct.method_allowlist[0] as PaymentMethod | undefined;
      if (first) setMethod(first);
    }
  }

  function handleFillBill(billId: string, outstanding: string) {
    setAllocInputs((prev) => ({ ...prev, [billId]: outstanding }));
    if (!grossAmount.trim()) setGrossAmount(outstanding);
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (submittingRef.current || createMutation.isPending) return;
    if (!supplierId || !paymentAccountId) return;
    if (
      summary.hasInvalid ||
      summary.hasOverAllocation ||
      summary.hasLineOverBill
    ) {
      return;
    }
    submittingRef.current = true;
    setActionError(null);
    try {
      const created = await createIntent.runOnce((key) =>
        createMutation.mutateAsync({
          payload: {
            supplier_id: supplierId,
            payment_account_id: paymentAccountId,
            effective_date: effectiveDate,
            method,
            gross_amount: grossAmount.trim(),
            raw_reference: rawReference.trim() || null,
            canonical_transaction_id: isBankMethod
              ? canonicalTxId.trim() || null
              : null,
            cash_voucher_no: !isBankMethod
              ? cashVoucherNo.trim() || null
              : null,
            evidence_ref: evidenceRef.trim() || null,
            memo: memo.trim() || null,
            initial_allocations: activeAllocations.map((a) => ({
              bill_id: a.bill_id,
              amount: a.amount,
              expected_settlement_version: a.settlement_version,
            })),
          },
          idempotencyKey: key,
        })
      );
      if (created) {
        toast({ title: "Supplier payment draft saved.", variant: "success" });
        router.push(`/finance/supplier-payments/${created.id}`);
      }
    } catch (err) {
      setActionError(err);
    } finally {
      submittingRef.current = false;
    }
  }

  return (
    <div className="min-w-0 space-y-6">
      <Breadcrumbs
        items={[
          { label: "Finance", href: "/finance" },
          { label: "Supplier Payments", href: "/finance/supplier-payments" },
          { label: "New Payment" },
        ]}
      />

      <PageHeader
        title="New Supplier Payment Draft"
        description="Drafts do not reserve funds or post to the General Ledger. Assigns a sequential PAY number upon authorized posting."
      />

      <SupplierPaymentsCaNotice />

      {settingsQuery.data && !settingsQuery.data.supplier_payments_enabled ? (
        <div
          role="alert"
          className="rounded-lg border border-warning/40 bg-warning/10 px-4 py-3 text-sm"
        >
          Supplier payments are not activated for this organization. Ask an Admin
          to activate them under{" "}
          <Link
            href="/finance/supplier-payments/settings"
            className="font-medium underline"
          >
            Supplier Payment Settings
          </Link>
          .
        </div>
      ) : null}

      <SupplierPaymentsFeedback
        error={actionError}
        fallback="Could not create supplier payment draft."
      />

      <form className="space-y-6" onSubmit={(e) => void handleSubmit(e)}>
        <Card>
          <CardHeader>
            <CardTitle>Payment Details</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-4 md:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="spSupplier">Supplier</Label>
              <Select
                id="spSupplier"
                required
                value={supplierId}
                onChange={(e) => {
                  setSupplierId(e.target.value);
                  setAllocInputs({});
                }}
                className="min-h-[44px] sm:min-h-0"
              >
                <option value="">Select supplier…</option>
                {(suppliersQuery.data?.items ?? []).map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.code} — {s.name}
                  </option>
                ))}
              </Select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="spPayAcct">Payment Account (Cash / Bank)</Label>
              <Select
                id="spPayAcct"
                required
                value={paymentAccountId}
                onChange={(e) => handleAccountChange(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              >
                <option value="">Select payment account…</option>
                {activeAccounts.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.code} — {a.name} ({a.account_kind}, {a.currency})
                  </option>
                ))}
              </Select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="spDate">Effective Accounting Date</Label>
              <Input
                id="spDate"
                type="date"
                required
                value={effectiveDate}
                onChange={(e) => setEffectiveDate(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="spMethod">Method</Label>
              <Select
                id="spMethod"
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

            <div className="space-y-1.5">
              <Label htmlFor="spGross">Gross Amount ({currency})</Label>
              <Input
                id="spGross"
                inputMode="decimal"
                placeholder="0.00"
                required
                value={grossAmount}
                onChange={(e) => setGrossAmount(e.target.value)}
                className="min-h-[44px] font-mono tabular-nums sm:min-h-0"
              />
            </div>

            {isBankMethod ? (
              <div className="space-y-1.5">
                <Label htmlFor="spUtr">
                  Canonical Bank Transaction ID (UTR)
                </Label>
                <Input
                  id="spUtr"
                  required
                  placeholder="Exact bank-issued UTR / ref"
                  value={canonicalTxId}
                  onChange={(e) => setCanonicalTxId(e.target.value)}
                  className="min-h-[44px] font-mono sm:min-h-0"
                />
              </div>
            ) : (
              <div className="space-y-1.5">
                <Label htmlFor="spVoucher">Cash Voucher #</Label>
                <Input
                  id="spVoucher"
                  required
                  placeholder="e.g. CV-2026-001"
                  value={cashVoucherNo}
                  onChange={(e) => setCashVoucherNo(e.target.value)}
                  className="min-h-[44px] font-mono sm:min-h-0"
                />
              </div>
            )}

            <div className="space-y-1.5">
              <Label htmlFor="spRawRef">External Reference (optional)</Label>
              <Input
                id="spRawRef"
                value={rawReference}
                onChange={(e) => setRawReference(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="spEvidence">Evidence Ref (optional)</Label>
              <Input
                id="spEvidence"
                placeholder="e.g. bank-advice-2026-12"
                value={evidenceRef}
                onChange={(e) => setEvidenceRef(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>

            <div className="space-y-1.5 md:col-span-2">
              <Label htmlFor="spMemo">Memo (optional)</Label>
              <Input
                id="spMemo"
                value={memo}
                onChange={(e) => setMemo(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>

            {dupWarning ? (
              <div
                role="note"
                className="flex items-start gap-2 rounded-lg border border-warning/40 bg-warning/10 px-3 py-2 text-xs md:col-span-2"
              >
                <AlertTriangle
                  className="mt-0.5 h-4 w-4 shrink-0 text-warning"
                  aria-hidden="true"
                />
                <span>
                  A supplier payment matching <code>{dupSearchRef}</code> already
                  exists. Duplicate bank transaction IDs / cash vouchers are
                  rejected on posting.
                </span>
              </div>
            ) : null}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Optional Initial Bill Allocations</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {!supplierId ? (
              <p className="text-sm text-muted-foreground">
                Select a supplier above to load open posted AP bills as of{" "}
                <span className="font-mono">{effectiveDate}</span>. Leave blank to
                record a full Supplier Advance (1410).
              </p>
            ) : openItemsQuery.isLoading ? (
              <Skeleton className="h-32 w-full" />
            ) : openItems.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                No open AP bills for this supplier as of {effectiveDate}. The full
                payment amount will remain as a Supplier Advance (1410).
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-border text-xs uppercase text-muted-foreground">
                    <tr>
                      <th className="py-2 pr-3">Bill #</th>
                      <th className="py-2 pr-3">Supplier Inv #</th>
                      <th className="py-2 pr-3">Date</th>
                      <th className="py-2 pr-3 text-right">Outstanding</th>
                      <th className="py-2 pr-3 text-right">Apply Amount</th>
                      <th className="py-2 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {openItems.map((item) => (
                      <tr
                        key={item.bill_id}
                        className={
                          initialBillId === item.bill_id ? "bg-primary/5" : ""
                        }
                      >
                        <td className="py-2 pr-3 font-mono">
                          {item.bill_number ?? "POSTED"}
                        </td>
                        <td className="py-2 pr-3 font-mono text-xs">
                          {item.supplier_invoice_number}
                        </td>
                        <td className="py-2 pr-3 font-mono text-xs">
                          {item.posting_date}
                        </td>
                        <td className="py-2 pr-3 text-right font-mono tabular-nums">
                          {item.currency} {item.outstanding_amount}
                        </td>
                        <td className="py-2 pr-3 text-right">
                          <Input
                            aria-label={`Apply amount for ${item.bill_number ?? item.supplier_invoice_number}`}
                            inputMode="decimal"
                            placeholder="0.00"
                            value={allocInputs[item.bill_id] ?? ""}
                            onChange={(e) =>
                              setAllocInputs((prev) => ({
                                ...prev,
                                [item.bill_id]: e.target.value,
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
                              handleFillBill(item.bill_id, item.outstanding_amount)
                            }
                          >
                            Full
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <div className="grid gap-3 rounded-lg border border-border bg-surface-subtle p-3 text-sm sm:grid-cols-3">
              <div>
                <p className="text-xs text-muted-foreground">Gross Payment</p>
                <p className="font-mono font-semibold tabular-nums">
                  {currency} {grossAmount.trim() || "0.00"}
                </p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Allocated Total</p>
                <p className="font-mono font-semibold tabular-nums">
                  {currency} {summary.formattedAllocated}
                </p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">
                  Unallocated Advance (1410)
                </p>
                <p className="font-mono font-semibold tabular-nums">
                  {summary.formattedAdvance !== null
                    ? `${currency} ${summary.formattedAdvance}`
                    : "—"}
                </p>
              </div>
            </div>

            {summary.hasOverAllocation ? (
              <p className="text-xs font-medium text-danger">
                Total allocations exceed the gross payment amount.
              </p>
            ) : null}
            {summary.hasLineOverBill ? (
              <p className="text-xs font-medium text-danger">
                One or more allocations exceed the bill&apos;s server-reported
                outstanding balance.
              </p>
            ) : null}
          </CardContent>
        </Card>

        <div className="flex flex-wrap justify-end gap-2">
          <Link href="/finance/supplier-payments">
            <Button
              type="button"
              variant="outline"
              className="min-h-[44px] sm:min-h-0"
            >
              Cancel
            </Button>
          </Link>
          <Button
            type="submit"
            disabled={
              createMutation.isPending ||
              !supplierId ||
              !paymentAccountId ||
              summary.hasInvalid ||
              summary.hasOverAllocation ||
              summary.hasLineOverBill
            }
            className="min-h-[44px] sm:min-h-0"
          >
            <Save className="mr-1.5 h-4 w-4" aria-hidden="true" />
            {createMutation.isPending ? "Saving..." : "Save Draft"}
          </Button>
        </div>
      </form>
    </div>
  );
}
