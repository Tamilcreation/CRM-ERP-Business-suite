"use client";

import { AlertTriangle, Plus, Receipt } from "lucide-react";
import Link from "next/link";

import { AR_PERMS, ArStatusBadge } from "@/components/finance/ar-helpers";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useArInvoices } from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import type { SalesOrderDetail } from "@/types/sales";

const INVOICEABLE_STATUSES = new Set([
  "handed_off",
  "ready_for_invoicing",
  "partially_invoicing",
  "partially_invoiced",
]);

export function SalesOrderArPanel({ order }: { order: SalesOrderDetail }) {
  const { hasPermission } = useAuth();
  const canReadInvoices = hasPermission(AR_PERMS.INVOICES_READ);
  const canCreateInvoice = hasPermission(AR_PERMS.INVOICES_CREATE);

  const invoicesQuery = useArInvoices(
    { sales_order_id: order.id, limit: 100 },
    canReadInvoices
  );

  if (!canReadInvoices && !canCreateInvoice) return null;

  const invoices = invoicesQuery.data?.items ?? [];
  const isLegacyExternal =
    order.invoicing_status === "invoiced" &&
    !invoicesQuery.isLoading &&
    invoices.length === 0;
  const canCreateFromOrder =
    canCreateInvoice &&
    order.status !== "cancelled" &&
    INVOICEABLE_STATUSES.has(order.invoicing_status);

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <Receipt className="h-4 w-4 text-primary" aria-hidden="true" />
              <CardTitle>AR Invoices</CardTitle>
            </div>
            <CardDescription>
              Linked customer invoices derived from this Sales Order. Billed
              quantity updates solely from issued, non-void invoices (A2).
            </CardDescription>
          </div>
          {canCreateFromOrder ? (
            <Button
              asChild
              size="sm"
              className="min-h-[44px] sm:min-h-0"
            >
              <Link href={`/finance/invoices/new?orderId=${order.id}`}>
                <Plus className="mr-1.5 h-3.5 w-3.5" />
                Create invoice draft
              </Link>
            </Button>
          ) : null}
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {isLegacyExternal ? (
          <div
            role="note"
            className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-subtle px-4 py-3 text-sm text-warning-subtle-foreground"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <p>
              <strong>Legacy externally invoiced order (A1):</strong> This Sales
              Order was marked invoiced externally with no AR invoice record.
              Creating an AR invoice from this order is blocked (
              <code>409 order_invoiced_externally</code>).
            </p>
          </div>
        ) : null}

        {canReadInvoices ? (
          invoicesQuery.isLoading ? (
            <Skeleton className="h-16 w-full" />
          ) : invoices.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              No AR invoices linked to this order yet.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[540px] text-left text-sm">
                <thead>
                  <tr className="border-b border-border text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="py-2 pr-3">Number</th>
                    <th className="py-2 pr-3">Date</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2 pr-3 text-right">Grand Total</th>
                    <th className="py-2 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {invoices.map((inv) => (
                    <tr key={inv.id}>
                      <td className="py-2.5 pr-3 font-mono font-medium">
                        {inv.invoice_number ?? "DRAFT"}
                      </td>
                      <td className="py-2.5 pr-3 font-mono text-xs text-muted-foreground">
                        {inv.invoice_date}
                      </td>
                      <td className="py-2.5 pr-3">
                        <ArStatusBadge status={inv.status} />
                      </td>
                      <td className="py-2.5 pr-3 text-right font-mono tabular-nums">
                        {inv.currency} {inv.grand_total}
                      </td>
                      <td className="py-2.5 text-right">
                        <Button
                          asChild
                          size="sm"
                          variant="outline"
                          className="min-h-[44px] sm:min-h-0"
                        >
                          <Link href={`/finance/invoices/${inv.id}`}>View</Link>
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        ) : null}

        <div className="border-t border-border pt-3">
          <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Order Lines (Billing Status: {order.invoicing_status.replace(/_/g, " ")})
          </h4>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[480px] text-left text-xs">
              <thead>
                <tr className="border-b border-border text-muted-foreground">
                  <th className="py-1.5 pr-3">SKU</th>
                  <th className="py-1.5 pr-3">Item</th>
                  <th className="py-1.5 pr-3 text-right">Ordered Qty</th>
                  <th className="py-1.5 text-right">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {order.lines.map((ln) => (
                  <tr key={ln.id}>
                    <td className="py-1.5 pr-3 font-mono">{ln.sku_snapshot}</td>
                    <td className="py-1.5 pr-3">{ln.name_snapshot}</td>
                    <td className="py-1.5 pr-3 text-right font-mono tabular-nums">
                      {ln.quantity}
                    </td>
                    <td className="py-1.5 text-right text-muted-foreground">
                      {order.invoicing_status === "invoiced"
                        ? "Fully billed"
                        : order.invoicing_status === "partially_invoiced"
                          ? "Partial — see draft"
                          : "Unbilled"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
