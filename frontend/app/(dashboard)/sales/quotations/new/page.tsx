"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, type FormEvent } from "react";

import { canReadCrmOwners } from "@/components/crm/work-display";
import { PageHeader } from "@/components/layout/page-header";
import {
  DocumentLineModal,
  type DocumentLineFormValue,
} from "@/components/sales/document-line-modal";
import {
  SALES_PERMS,
  SalesFeedback,
  formatMoney,
  useIdempotencyIntent,
} from "@/components/sales/sales-helpers";
import { SalesRouteGuard } from "@/components/sales/sales-route-guard";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { DateInput } from "@/components/ui/date-input";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import { useAccounts, useActiveTenantId, useContacts, useCrmOwners } from "@/hooks/use-crm";
import { useCreateQuotation, usePriceBooks } from "@/hooks/use-sales";
import { listDeals } from "@/services/deals";
import { toast } from "@/stores/toast-store";
import { SALES_LIMITS } from "@/types/sales";

function NewQuotationInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const tenantId = useActiveTenantId();
  const { hasPermission } = useAuth();

  const prefillDealId = searchParams.get("dealId") ?? "";
  const prefillAccountId = searchParams.get("accountId") ?? "";

  const canReadAccounts =
    hasPermission("crm:accounts:read") || hasPermission("crm:accounts:read_all");
  const canReadContacts =
    hasPermission("crm:contacts:read") || hasPermission("crm:contacts:read_all");
  const canReadDeals =
    hasPermission("crm:deals:read") || hasPermission("crm:deals:read_all");
  const canReadPriceBooks = hasPermission(SALES_PERMS.PRICE_BOOKS_READ);
  const canAssign = hasPermission(SALES_PERMS.QUOTATIONS_ASSIGN);
  const canListOwners = canAssign && canReadCrmOwners(hasPermission);
  const canReadQuotations =
    hasPermission(SALES_PERMS.QUOTATIONS_READ) ||
    hasPermission(SALES_PERMS.QUOTATIONS_READ_ALL);

  const accountsQuery = useAccounts({ limit: 100, offset: 0 }, canReadAccounts);
  const contactsQuery = useContacts({ limit: 100, offset: 0 }, canReadContacts);
  const dealsQuery = useQuery({
    queryKey: ["crm", tenantId ?? "none", "deals", "for-quotation"],
    queryFn: ({ signal }) => listDeals({ limit: 100, offset: 0 }, signal),
    enabled: Boolean(tenantId && canReadDeals),
  });
  const ownersQuery = useCrmOwners(canListOwners);
  const priceBooksQuery = usePriceBooks(
    { is_active: true, limit: 100, offset: 0 },
    canReadPriceBooks
  );

  const createQuotation = useCreateQuotation();
  const idempotency = useIdempotencyIntent();

  const [accountId, setAccountId] = useState(prefillAccountId);
  const [dealId, setDealId] = useState(prefillDealId);
  const [contactId, setContactId] = useState("");
  const [ownerMembershipId, setOwnerMembershipId] = useState("");
  const [priceBookId, setPriceBookId] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [validUntil, setValidUntil] = useState("");
  const [notes, setNotes] = useState("");
  const [termsText, setTermsText] = useState("");
  const [copyDealLines, setCopyDealLines] = useState(Boolean(prefillDealId));
  const [stagedLines, setStagedLines] = useState<DocumentLineFormValue[]>([]);
  const [lineModalOpen, setLineModalOpen] = useState(false);
  const [submitError, setSubmitError] = useState<unknown>(null);
  const [createdQuoteNumber, setCreatedQuoteNumber] = useState<string | null>(null);

  const selectedDeal = (dealsQuery.data?.items ?? []).find((d) => d.id === dealId);

  useEffect(() => {
    if (!selectedDeal) return;
    if (selectedDeal.account_id && !accountId) {
      setAccountId(selectedDeal.account_id);
    }
    if (selectedDeal.currency) {
      setCurrency(selectedDeal.currency);
    }
  }, [selectedDeal, accountId]);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setSubmitError(null);

    try {
      const created = await idempotency.runOnce((key) =>
        createQuotation.mutateAsync({
          payload: {
            account_id: accountId.trim(),
            deal_id: dealId.trim() || null,
            contact_id: contactId.trim() || null,
            owner_membership_id:
              canAssign && ownerMembershipId.trim()
                ? ownerMembershipId.trim()
                : null,
            price_book_id: priceBookId.trim() || null,
            currency: currency.trim() ? currency.trim().toUpperCase() : null,
            valid_until: validUntil || null,
            notes: notes.trim() || null,
            terms_text: termsText.trim() || null,
            copy_deal_lines: Boolean(dealId.trim()) ? copyDealLines : false,
            lines:
              !dealId.trim() || !copyDealLines
                ? stagedLines.map((line) => ({
                    product_id: line.product_id,
                    description: line.description,
                    quantity: line.quantity,
                    unit_price: line.unit_price,
                    discount_pct: line.discount_pct,
                    price_book_id: line.price_book_id,
                  }))
                : null,
          },
          idempotencyKey: key,
        })
      );
      if (!created) return;
      toast({
        title: `Created quotation ${created.quote_number}.`,
        variant: "success",
      });
      if (canReadQuotations) {
        router.push(`/sales/quotations/${created.id}`);
      } else {
        setCreatedQuoteNumber(created.quote_number);
      }
    } catch (err) {
      setSubmitError(err);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Sales" },
              { label: "Quotations", href: "/sales/quotations" },
              { label: "New quotation" },
            ]}
          />
        }
        title="New quotation"
        description="Draft a commercial proposal from an open deal or directly for an account."
        actions={
          <Button asChild variant="outline">
            <Link href="/sales/quotations">
              <ArrowLeft className="h-4 w-4" aria-hidden="true" />
              <span>All quotations</span>
            </Link>
          </Button>
        }
      />

      {createdQuoteNumber ? (
        <Card>
          <CardHeader>
            <CardTitle>Quotation created</CardTitle>
            <CardDescription>
              Draft quotation {createdQuoteNumber} was saved.
            </CardDescription>
          </CardHeader>
          <CardFooter>
            <Button asChild variant="outline">
              <Link href="/dashboard">Return to Overview</Link>
            </Button>
          </CardFooter>
        </Card>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-6">
          <SalesFeedback error={submitError} />

          <Card>
            <CardHeader>
              <CardTitle>Commercial header</CardTitle>
              <CardDescription>
                Select company, optional linked deal, currency, and commercial terms.
              </CardDescription>
            </CardHeader>
            <CardContent className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="quo-account">Company</Label>
                {canReadAccounts ? (
                  <Select
                    id="quo-account"
                    value={accountId}
                    onChange={(e) => setAccountId(e.target.value)}
                    required
                  >
                    <option value="">Select company…</option>
                    {(accountsQuery.data?.items ?? []).map((acc) => (
                      <option key={acc.id} value={acc.id}>
                        {acc.name}
                      </option>
                    ))}
                  </Select>
                ) : (
                  <Input
                    id="quo-account"
                    value={accountId}
                    onChange={(e) => setAccountId(e.target.value)}
                    required
                    placeholder="Account UUID"
                  />
                )}
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="quo-deal">Linked deal (optional)</Label>
                {canReadDeals ? (
                  <Select
                    id="quo-deal"
                    value={dealId}
                    onChange={(e) => {
                      const next = e.target.value;
                      setDealId(next);
                      setCopyDealLines(Boolean(next));
                    }}
                  >
                    <option value="">No linked deal</option>
                    {(dealsQuery.data?.items ?? []).map((deal) => (
                      <option key={deal.id} value={deal.id}>
                        {deal.title} ({deal.currency} {deal.amount})
                      </option>
                    ))}
                  </Select>
                ) : (
                  <Input
                    id="quo-deal"
                    value={dealId}
                    onChange={(e) => setDealId(e.target.value)}
                    placeholder="Optional Deal UUID"
                  />
                )}
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="quo-contact">Primary contact (optional)</Label>
                {canReadContacts ? (
                  <Select
                    id="quo-contact"
                    value={contactId}
                    onChange={(e) => setContactId(e.target.value)}
                  >
                    <option value="">No contact selected</option>
                    {(contactsQuery.data?.items ?? []).map((contact) => (
                      <option key={contact.id} value={contact.id}>
                        {contact.first_name} {contact.last_name}
                      </option>
                    ))}
                  </Select>
                ) : (
                  <Input
                    id="quo-contact"
                    value={contactId}
                    onChange={(e) => setContactId(e.target.value)}
                    placeholder="Optional Contact UUID"
                  />
                )}
              </div>

              {canAssign ? (
                <div className="space-y-1.5">
                  <Label htmlFor="quo-owner">Owner (optional)</Label>
                  {canListOwners ? (
                    <Select
                      id="quo-owner"
                      value={ownerMembershipId}
                      onChange={(e) => setOwnerMembershipId(e.target.value)}
                    >
                      <option value="">Current user (default)</option>
                      {(ownersQuery.data ?? []).map((owner) => (
                        <option key={owner.id} value={owner.id}>
                          {owner.display_name}
                        </option>
                      ))}
                    </Select>
                  ) : (
                    <Input
                      id="quo-owner"
                      value={ownerMembershipId}
                      onChange={(e) => setOwnerMembershipId(e.target.value)}
                      placeholder="Optional Membership UUID"
                    />
                  )}
                </div>
              ) : null}

              {canReadPriceBooks ? (
                <div className="space-y-1.5">
                  <Label htmlFor="quo-price-book">Price book (optional)</Label>
                  <Select
                    id="quo-price-book"
                    value={priceBookId}
                    onChange={(e) => setPriceBookId(e.target.value)}
                  >
                    <option value="">Auto-resolve</option>
                    {(priceBooksQuery.data?.items ?? []).map((book) => (
                      <option key={book.id} value={book.id}>
                        {book.name} ({book.currency})
                      </option>
                    ))}
                  </Select>
                </div>
              ) : null}

              <div className="space-y-1.5">
                <Label htmlFor="quo-currency">Currency</Label>
                <Input
                  id="quo-currency"
                  value={currency}
                  maxLength={3}
                  onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                  placeholder="USD"
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="quo-valid-until">Valid until</Label>
                <DateInput
                  id="quo-valid-until"
                  value={validUntil}
                  onChange={(e) => setValidUntil(e.target.value)}
                />
              </div>

              {dealId.trim() ? (
                <div className="sm:col-span-2">
                  <label className="flex min-h-[44px] items-center gap-2 text-sm text-foreground sm:min-h-0">
                    <input
                      type="checkbox"
                      checked={copyDealLines}
                      onChange={(e) => setCopyDealLines(e.target.checked)}
                      className="h-4 w-4 rounded border-border-strong text-primary focus:ring-ring"
                    />
                    <span>
                      Copy active line items from linked deal (preserving deal snapshot pricing)
                    </span>
                  </label>
                </div>
              ) : null}

              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="quo-notes">Internal notes</Label>
                <textarea
                  id="quo-notes"
                  rows={2}
                  maxLength={SALES_LIMITS.MAX_TEXT_LENGTH}
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  className="w-full rounded-md border border-border-strong bg-surface px-3 py-2 text-sm text-foreground shadow-card"
                />
              </div>

              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="quo-terms">Customer terms</Label>
                <textarea
                  id="quo-terms"
                  rows={2}
                  maxLength={SALES_LIMITS.MAX_TEXT_LENGTH}
                  value={termsText}
                  onChange={(e) => setTermsText(e.target.value)}
                  className="w-full rounded-md border border-border-strong bg-surface px-3 py-2 text-sm text-foreground shadow-card"
                />
              </div>
            </CardContent>
          </Card>

          {(!dealId.trim() || !copyDealLines) ? (
            <Card>
              <CardHeader className="flex flex-row items-center justify-between gap-2">
                <div>
                  <CardTitle>Initial lines (optional)</CardTitle>
                  <CardDescription>
                    Add catalog lines now or add them after the draft is created.
                  </CardDescription>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={stagedLines.length >= SALES_LIMITS.MAX_LINES_PER_DOCUMENT}
                  onClick={() => setLineModalOpen(true)}
                >
                  <Plus className="h-4 w-4" aria-hidden="true" />
                  <span>Add line</span>
                </Button>
              </CardHeader>
              <CardContent>
                {stagedLines.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No initial lines staged yet.</p>
                ) : (
                  <ul className="divide-y divide-border text-sm">
                    {stagedLines.map((line, index) => (
                      <li
                        key={`${line.product_id}-${index}`}
                        className="flex flex-wrap items-center justify-between gap-2 py-2"
                      >
                        <div>
                          <div className="font-medium">
                            {line.product_label ?? line.product_id}
                          </div>
                          <div className="text-xs text-muted-foreground tabular-nums">
                            Qty {line.quantity} · Discount {line.discount_pct}%
                            {line.unit_price
                              ? ` · Override ${formatMoney(line.unit_price, currency)}`
                              : " · Catalog pricing"}
                          </div>
                        </div>
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={() =>
                            setStagedLines((prev) => prev.filter((_, i) => i !== index))
                          }
                          aria-label={`Remove staged line ${index + 1}`}
                        >
                          <Trash2 className="h-3.5 w-3.5 text-destructive" aria-hidden="true" />
                        </Button>
                      </li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          ) : null}

          <div className="flex flex-wrap justify-end gap-2">
            <Button asChild type="button" variant="outline">
              <Link href="/sales/quotations">Cancel</Link>
            </Button>
            <Button type="submit" disabled={createQuotation.isPending}>
              {createQuotation.isPending ? "Creating..." : "Create quotation"}
            </Button>
          </div>
        </form>
      )}

      {lineModalOpen ? (
        <DocumentLineModal
          open={lineModalOpen}
          onClose={() => setLineModalOpen(false)}
          title="Add quotation line"
          currency={currency.trim().toUpperCase() || "USD"}
          accountId={accountId.trim() || null}
          defaultPriceBookId={priceBookId.trim() || null}
          onSubmitLine={async (line) => {
            setStagedLines((prev) => [...prev, line]);
          }}
        />
      ) : null}
    </div>
  );
}

export default function NewQuotationPage() {
  return (
    <SalesRouteGuard
      permissions={[SALES_PERMS.QUOTATIONS_CREATE]}
      title="New Quotation"
    >
      <Suspense
        fallback={
          <div className="space-y-4">
            <Skeleton className="h-10 w-64" />
            <Skeleton className="h-64 w-full" />
          </div>
        }
      >
        <NewQuotationInner />
      </Suspense>
    </SalesRouteGuard>
  );
}
