"use client";

import { CheckCircle2, Download, AlertTriangle } from "lucide-react";
import { AP_PERMS } from "@/components/finance/ap-helpers";
import {
  ApControlPanel,
  GrniControlPanel,
} from "@/components/finance/ap-reconciliation-panels";
import { InventoryControlPanel } from "@/components/finance/inventory-control-panel";
import { INVENTORY_GL_READ } from "@/services/inventory-gl";
import { useState } from "react";

import { AR_PERMS, ArFeedback } from "@/components/finance/ar-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { RECEIPTS_PERMS } from "@/components/finance/payments-helpers";
import {
  CustomerAdvancesPanel,
  CustomerOutstandingPanel,
} from "@/components/finance/payments-reconciliation-panels";
import { SUPPLIER_PAYMENTS_PERMS } from "@/components/finance/supplier-payments-helpers";
import {
  ApOpenItemsPanel,
  SupplierAdvancesPanel,
  SupplierOutstandingPanel,
} from "@/components/finance/supplier-payments-reconciliation-panels";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { useArControlReconciliation } from "@/hooks/use-ar";
import { useAuth } from "@/hooks/use-auth";
import { exportArInvoicesCsv } from "@/services/ar";
import { toast } from "@/stores/toast-store";

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export default function ArReconciliationPage() {
  const { hasPermission, context } = useAuth();
  const orgKey = context?.active_organization?.id ?? "none";
  return (
    <FinanceRouteGuard
      anyPermissions={[
        AR_PERMS.RECONCILIATION_READ,
        INVENTORY_GL_READ,
        AP_PERMS.RECONCILIATION_READ,
        RECEIPTS_PERMS.READ,
        SUPPLIER_PAYMENTS_PERMS.READ,
      ]}
      title="Control reconciliation"
    >
      <div className="space-y-6">
        {hasPermission(AR_PERMS.RECONCILIATION_READ) ? (
          <>
            <ArControlPanel key={`ar-${orgKey}`} />
            <CustomerAdvancesPanel key={`adv-${orgKey}`} />
          </>
        ) : null}
        {hasPermission(RECEIPTS_PERMS.READ) ? (
          <CustomerOutstandingPanel key={`co-${orgKey}`} />
        ) : null}
        <InventoryControlPanel />
        {hasPermission(AP_PERMS.RECONCILIATION_READ) ? (
          <>
            <ApControlPanel key={`ap-${orgKey}`} />
            <GrniControlPanel key={`grni-${orgKey}`} />
            <SupplierAdvancesPanel key={`supadv-${orgKey}`} />
            <SupplierOutstandingPanel key={`supout-${orgKey}`} />
          </>
        ) : null}
        {hasPermission(SUPPLIER_PAYMENTS_PERMS.READ) ? (
          <ApOpenItemsPanel key={`apoi-${orgKey}`} />
        ) : null}
      </div>
    </FinanceRouteGuard>
  );
}

function ArControlPanel() {
  const { hasPermission } = useAuth();
  const canExport = hasPermission(AR_PERMS.INVOICES_EXPORT);
  const [asOfDate, setAsOfDate] = useState(todayIso());
  const [exporting, setExporting] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);

  const reconQuery = useArControlReconciliation(asOfDate);
  const recon = reconQuery.data;

  async function handleExportInvoices() {
    setActionError(null);
    setExporting(true);
    try {
      const csvText = await exportArInvoicesCsv({ date_to: asOfDate });
      const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `ar-invoices-as-of-${asOfDate}.csv`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast({ title: "Exported AR invoices CSV.", variant: "success" });
    } catch (err) {
      setActionError(err);
    } finally {
      setExporting(false);
    }
  }

  return (
    <FinanceRouteGuard
      permission={AR_PERMS.RECONCILIATION_READ}
      title="AR Control Reconciliation"
    >
      <div className="space-y-6">
        <Breadcrumbs
          items={[
            { label: "Finance", href: "/finance" },
            { label: "AR Reconciliation" },
          ]}
        />

        <PageHeader
          title="AR Control Reconciliation"
          description="Live subledger-to-GL tie-out using effective accounting dates (A3/A22). Manual journals touching the AR control account appear under manual_or_other."
          actions={
            <div className="flex flex-wrap items-end gap-3">
              <div className="space-y-1">
                <Label htmlFor="reconAsOf">As-of Date</Label>
                <Input
                  id="reconAsOf"
                  type="date"
                  value={asOfDate}
                  onChange={(e) => setAsOfDate(e.target.value)}
                />
              </div>
              {canExport ? (
                <Button
                  type="button"
                  variant="outline"
                  className="min-h-[44px] sm:min-h-0"
                  disabled={exporting}
                  onClick={() => void handleExportInvoices()}
                >
                  <Download className="mr-1.5 h-4 w-4" />
                  {exporting ? "Exporting..." : "Export Invoices CSV"}
                </Button>
              ) : null}
            </div>
          }
        />

        <ArFeedback error={actionError} fallback="Export failed." />

        {reconQuery.isLoading ? (
          <Skeleton className="h-64 w-full" />
        ) : reconQuery.isError || !recon ? (
          <ErrorState
            message="Could not load AR control reconciliation."
            onRetry={() => void reconQuery.refetch()}
          />
        ) : (
          <div className="space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface px-4 py-3">
              <div>
                <p className="text-sm font-medium">
                  Control Account:{" "}
                  <span className="font-mono">
                    {recon.ar_control_account_code}
                  </span>{" "}
                  — {recon.ar_control_account_name}
                </p>
                <p className="text-xs text-muted-foreground">
                  As of {recon.as_of_date} ({recon.currency})
                </p>
              </div>
              <Badge variant={recon.is_reconciled ? "success" : "danger"}>
                {recon.is_reconciled ? (
                  <span className="flex items-center gap-1">
                    <CheckCircle2 className="h-3.5 w-3.5" /> Reconciled (0.00 variance)
                  </span>
                ) : (
                  <span className="flex items-center gap-1">
                    <AlertTriangle className="h-3.5 w-3.5" /> Variance detected
                  </span>
                )}
              </Badge>
            </div>

            <div className="grid gap-4 md:grid-cols-2">
              <Card>
                <CardHeader>
                  <CardTitle>AR Subledger (Effective Date)</CardTitle>
                </CardHeader>
                <CardContent className="space-y-2 text-sm">
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Issued invoices</span>
                    <span className="font-mono tabular-nums">
                      {recon.currency} {recon.issued_invoices_total}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Issued debit notes (+)</span>
                    <span className="font-mono tabular-nums">
                      {recon.currency} {recon.issued_debit_notes_total}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Issued credit notes (-)</span>
                    <span className="font-mono tabular-nums">
                      {recon.currency} {recon.issued_credit_notes_total}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Net applied receipts (-)</span>
                    <span className="font-mono tabular-nums">
                      {recon.currency} {recon.net_applied_receipts}
                    </span>
                  </div>
                  <div className="flex justify-between border-t border-border pt-2 font-semibold">
                    <span>Subledger balance</span>
                    <span className="font-mono tabular-nums">
                      {recon.currency} {recon.subledger_balance}
                    </span>
                  </div>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>GL Control Account Breakdown</CardTitle>
                </CardHeader>
                <CardContent className="space-y-2 text-sm">
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">AR module posted</span>
                    <span className="font-mono tabular-nums">
                      {recon.currency} {recon.ar_module_posted}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Payments module posted</span>
                    <span className="font-mono tabular-nums">
                      {recon.currency} {recon.payments_module_posted}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">manual_or_other (manual JEs)</span>
                    <span className="font-mono tabular-nums">
                      {recon.currency} {recon.manual_or_other}
                    </span>
                  </div>
                  <div className="flex justify-between border-t border-border pt-2 font-semibold">
                    <span>GL control balance</span>
                    <span className="font-mono tabular-nums">
                      {recon.currency} {recon.gl_control_balance}
                    </span>
                  </div>
                  <div className="flex justify-between pt-1 text-sm font-semibold">
                    <span>Variance (Subledger − GL)</span>
                    <span
                      className={`font-mono tabular-nums ${
                        recon.is_reconciled ? "text-success" : "text-danger"
                      }`}
                    >
                      {recon.currency} {recon.variance}
                    </span>
                  </div>
                </CardContent>
              </Card>
            </div>
          </div>
        )}
      </div>
    </FinanceRouteGuard>
  );
}
