"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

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
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { useAuth } from "@/hooks/use-auth";
import { useAccounts, useActiveTenantId, useContacts, useCrmOwners } from "@/hooks/use-crm";
import { useCreateSalesOrder, usePriceBooks } from "@/hooks/use-sales";
import { listDeals } from "@/services/deals";
import { toast } from "@/stores/toast-store";
import { SALES_LIMITS } from "@/types/sales";

function NewSalesOrderContent() {
  const router = useRouter();
  const tenantId = useActiveTenantId();
  const { hasPermission } = useAuth();

  const canReadAccounts =
    hasPermission("crm:accounts:read") || hasPermission("crm:accounts:read_all");
  const canReadContacts =
    hasPermission("crm:contacts:read") || hasPermission("crm:contacts:read_all");
  const canReadDeals =
    hasPermission("crm:deals:read") || hasPermission("crm:deals:read_all");
  const canReadPriceBooks = hasPermission(SALES_PERMS.PRICE_BOOKS_READ);
  const canAssign = hasPermission(SALES_PERMS.ORDERS_ASSIGN);
  const canListOwners = canAssign && canReadCrmOwners(hasPermission);
  const canReadOrders =
    hasPermission(SALES_PERMS.ORDERS_READ) ||
    hasPermission(SALES_PERMS.ORDERS_READ_ALL);

  const accountsQuery = useAccounts({ limit: 100, offset: 0 }, canReadAccounts);
  const contactsQuery = useContacts({ limit: 100, offset: 0 }, canReadContacts);
  const dealsQuery = useQuery({
    queryKey: ["crm", tenantId ?? "none", "deals", "for-order"],
    queryFn: ({ signal }) => listDeals({ limit: 100, offset: 0 }, signal),
    enabled: Boolean(tenantId && canReadDeals),
  });
  const ownersQuery = useCrmOwners(canListOwners);
  const priceBooksQuery = usePriceBooks(
    { is_active: true, limit: 100, offset: 0 },
    canReadPriceBooks
  );

  const createOrder = useCreateSalesOrder();
  const idempotency = useIdempotencyIntent();

  const [accountId, setAccountId] = useState("");
  const [dealId, setDealId] = useState("");
  const [contactId, setContactId] = useState("");
  const [ownerMembershipId, setOwnerMembershipId] = useState("");
  const [priceBookId, setPriceBookId] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [notes, setNotes] = useState("");
  const [stagedLines, setStagedLines] = useState<DocumentLineFormValue[]>([]);
  const [lineModalOpen, setLineModalOpen] = useState(false);
  const [submitError, setSubmitError] = useState<unknown>(null);
  const [createdOrderNumber, setCreatedOrderNumber] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setSubmitError(null);

    try {
      const created = await idempotency.runOnce((key) =>
        createOrder.mutateAsync({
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
            notes: notes.trim() || null,
            lines: stagedLines.map((line) => ({
              product_id: line.product_id,
              description: line.description,
              quantity: line.quantity,
              unit_price: line.unit_price,
              discount_pct: line.discount_pct,
              price_book_id: line.price_book_id,
            })),
          },
          idempotencyKey: key,
        })
      );
      if (!created) return;
      toast({
        title: `Created sales order ${created.order_number}.`,
        variant: "success",
      });
      if (canReadOrders) {
        router.push(`/sales/orders/${created.id}`);
      } else {
        setCreatedOrderNumber(created.order_number);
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
              { label: "Sales Orders", href: "/sales/orders" },
              { label: "New sales order" },
            ]}
          />
        }
        title="New sales order"
        description="Create a direct draft sales order for a customer account."
        actions={
          <Button asChild variant="outline">
            <Link href="/sales/orders">
              <ArrowLeft className="h-4 w-4" aria-hidden="true" />
              <span>All orders</span>
            </Link>
          </Button>
        }
      />

      {createdOrderNumber ? (
        <Card>
          <CardHeader>
            <CardTitle>Sales order created</CardTitle>
            <CardDescription>
              Draft order {createdOrderNumber} was saved.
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
              <CardTitle>Order header</CardTitle>
              <CardDescription>
                Select the customer account, optional deal/contact, and currency.
              </CardDescription>
            </CardHeader>
            <CardContent className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="ord-account">Company</Label>
                {canReadAccounts ? (
                  <Select
                    id="ord-account"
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
                    id="ord-account"
                    value={accountId}
                    onChange={(e) => setAccountId(e.target.value)}
                    required
                    placeholder="Account UUID"
                  />
                )}
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="ord-deal">Linked deal (optional)</Label>
                {canReadDeals ? (
                  <Select
                    id="ord-deal"
                    value={dealId}
                    onChange={(e) => setDealId(e.target.value)}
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
                    id="ord-deal"
                    value={dealId}
                    onChange={(e) => setDealId(e.target.value)}
                    placeholder="Optional Deal UUID"
                  />
                )}
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="ord-contact">Primary contact (optional)</Label>
                {canReadContacts ? (
                  <Select
                    id="ord-contact"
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
                    id="ord-contact"
                    value={contactId}
                    onChange={(e) => setContactId(e.target.value)}
                    placeholder="Optional Contact UUID"
                  />
                )}
              </div>

              {canAssign ? (
                <div className="space-y-1.5">
                  <Label htmlFor="ord-owner">Owner (optional)</Label>
                  {canListOwners ? (
                    <Select
                      id="ord-owner"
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
                      id="ord-owner"
                      value={ownerMembershipId}
                      onChange={(e) => setOwnerMembershipId(e.target.value)}
                      placeholder="Optional Membership UUID"
                    />
                  )}
                </div>
              ) : null}

              {canReadPriceBooks ? (
                <div className="space-y-1.5">
                  <Label htmlFor="ord-price-book">Price book (optional)</Label>
                  <Select
                    id="ord-price-book"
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
                <Label htmlFor="ord-currency">Currency</Label>
                <Input
                  id="ord-currency"
                  value={currency}
                  maxLength={3}
                  onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                  placeholder="USD"
                />
              </div>

              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="ord-notes">Order notes</Label>
                <textarea
                  id="ord-notes"
                  rows={2}
                  maxLength={SALES_LIMITS.MAX_TEXT_LENGTH}
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  className="w-full rounded-md border border-border-strong bg-surface px-3 py-2 text-sm text-foreground shadow-card"
                />
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between gap-2">
              <div>
                <CardTitle>Order lines (optional)</CardTitle>
                <CardDescription>
                  Stage initial catalog lines or add them on the draft order detail page.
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

          <div className="flex flex-wrap justify-end gap-2">
            <Button asChild type="button" variant="outline">
              <Link href="/sales/orders">Cancel</Link>
            </Button>
            <Button type="submit" disabled={createOrder.isPending}>
              {createOrder.isPending ? "Creating..." : "Create sales order"}
            </Button>
          </div>
        </form>
      )}

      {lineModalOpen ? (
        <DocumentLineModal
          open={lineModalOpen}
          onClose={() => setLineModalOpen(false)}
          title="Add order line"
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

export default function NewSalesOrderPage() {
  return (
    <SalesRouteGuard
      permissions={[SALES_PERMS.ORDERS_CREATE]}
      title="New Sales Order"
    >
      <NewSalesOrderContent />
    </SalesRouteGuard>
  );
}
