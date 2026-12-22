"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { FinanceFeedback } from "@/components/finance/finance-helpers";
import { useAuth } from "@/hooks/use-auth";
import { getCutoverPreview, getInventoryControl, INVENTORY_GL_READ } from "@/services/inventory-gl";

export function InventoryControlPanel() {
  const { context, hasPermission } = useAuth();
  const tenant = context?.active_organization?.id;
  if (!tenant || !hasPermission(INVENTORY_GL_READ)) return null;
  return <InventoryControl key={tenant} tenant={tenant} />;
}

function InventoryControl({ tenant }: { tenant: string }) {
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const readiness = useQuery({
    queryKey: ["finance", tenant, "inventory-gl-preview"],
    queryFn: ({ signal }) => getCutoverPreview(tenant, signal),
  });
  const active = readiness.data?.inventory_gl_enabled === true;
  const query = useQuery({
    queryKey: ["finance", tenant, "inventory-control", date],
    queryFn: ({ signal }) => getInventoryControl(tenant, date, signal),
    enabled: active && Boolean(date),
  });
  const report = query.data;
  return <Card>
    <CardHeader><CardTitle>Inventory control reconciliation</CardTitle></CardHeader>
    <CardContent className="space-y-4">
      {readiness.isLoading && <p>Checking inventory GL activation...</p>}
      <FinanceFeedback error={readiness.error} fallback="Could not check inventory GL activation." />
      {readiness.isError && <Button className="min-h-[44px]" onClick={() => void readiness.refetch()}>Retry</Button>}
      {readiness.data && !active && <p role="status">Inventory GL posting is not enabled for this organization.</p>}
      {active && <>
        <Label htmlFor="inventory-as-of">As-of date</Label>
        <Input id="inventory-as-of" type="date" className="min-h-[44px] max-w-xs" value={date} onChange={(event) => setDate(event.target.value)} />
        {query.isLoading && <p>Loading inventory reconciliation...</p>}
        <FinanceFeedback error={query.error} fallback="Could not load inventory reconciliation." />
        {query.isError && <Button className="min-h-[44px]" onClick={() => void query.refetch()}>Retry</Button>}
        {report && <>
          <p>{report.currency} · Cutover {report.cutover_date} · As of {report.as_of_date}</p>
          <p role="status" className={report.valuation_complete && report.is_reconciled ? "text-success" : "text-danger"}>
            {!report.valuation_complete ? "Valuation incomplete" : report.is_reconciled ? "Reconciled" : "Variance detected"}
          </p>
          {!report.valuation_complete && <ul className="list-disc pl-5 text-sm">
            {report.incomplete_balances.map((balance) => <li key={balance.warehouse_id + balance.product_id}>Warehouse {balance.warehouse_id}, product {balance.product_id}, quantity {balance.on_hand_qty}, {balance.wac_status}</li>)}
          </ul>}
          <div className="grid gap-4 md:grid-cols-2">
            {[
              { title: report.inventory_account_code + " Inventory", opening: report.opening_on_hand_value, delta: report.post_cutover_on_hand_delta, subledger: report.subledger_on_hand_value, gl: report.gl_on_hand_balance, system: report.gl_on_hand_system_posted, other: report.gl_on_hand_manual_or_other, variance: report.variance_on_hand },
              { title: report.in_transit_account_code + " Inventory in Transit", opening: report.opening_in_transit_value, delta: report.post_cutover_in_transit_delta, subledger: report.subledger_in_transit_value, gl: report.gl_in_transit_balance, system: report.gl_in_transit_system_posted, other: report.gl_in_transit_manual_or_other, variance: report.variance_in_transit },
            ].map((account) => <Card key={account.title}>
              <CardHeader><CardTitle>{account.title}</CardTitle></CardHeader>
              <CardContent><dl className="space-y-2 text-sm">
                {[
                  ["Opening value", account.opening], ["Post-cutover delta", account.delta],
                  ["Subledger balance", account.subledger], ["GL balance", account.gl],
                  ["System posted", account.system], ["Manual or other", account.other], ["Variance", account.variance],
                ].map(([label, value], index) => <div key={label} className="flex flex-wrap justify-between gap-2"><dt>{label}</dt><dd className="font-mono tabular-nums">{!report.valuation_complete && [0, 1, 2, 6].includes(index) ? "Unavailable" : value}</dd></div>)}
              </dl></CardContent>
            </Card>)}
          </div>
        </>}
      </>}
    </CardContent>
  </Card>;
}
