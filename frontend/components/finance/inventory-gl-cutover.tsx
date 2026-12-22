"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { FinanceFeedback, formatCents, parseMoneyToCents } from "@/components/finance/finance-helpers";
import { useAuth } from "@/hooks/use-auth";
import { activateInventoryGl, getCutoverPreview, INVENTORY_GL_READ, INVENTORY_GL_MANAGE } from "@/services/inventory-gl";
import { ApiClientError } from "@/services/api-client";
import { createIdempotencyKey } from "@/services/sales";
import type { InventoryGlActivateResultRead, OpeningGrnLineInput } from "@/types/inventory-gl";

const scale = BigInt(10000);
const attemptKeys = new Map<string, string>();
function units(value: string): bigint | null {
  const match = /^(\d+)(?:\.(\d{1,4}))?$/.exec(value);
  return match ? BigInt(match[1] ?? "0") * scale + BigInt((match[2] ?? "").padEnd(4, "0")) : null;
}
function signedCents(value: string) {
  return value.startsWith("-") ? -(parseMoneyToCents(value.slice(1))!) : parseMoneyToCents(value)!;
}

export function InventoryGlCutoverCard() {
  const { context, hasPermission } = useAuth();
  const tenant = context?.active_organization?.id;
  if (!tenant || !hasPermission(INVENTORY_GL_READ)) return null;
  return <CutoverForm key={tenant} tenant={tenant} canManage={hasPermission(INVENTORY_GL_MANAGE)} />;
}

function CutoverForm({ tenant, canManage }: { tenant: string; canManage: boolean }) {
  const client = useQueryClient();
  const preview = useQuery({
    queryKey: ["finance", tenant, "inventory-gl-preview"],
    queryFn: ({ signal }) => getCutoverPreview(tenant, signal),
    refetchOnWindowFocus: false,
  });
  const [selected, setSelected] = useState<Record<string, OpeningGrnLineInput>>({});
  const [reviewed, setReviewed] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [pending, setPending] = useState(false);
  const [activated, setActivated] = useState<InventoryGlActivateResultRead | null>(null);
  const [error, setError] = useState<unknown>(null);
  const busy = useRef(false);
  const data = preview.data;
  const lines = Object.values(selected).sort((a, b) => a.grn_line_id.localeCompare(b.grn_line_id));
  const payload = { cutover_date: data?.expected_cutover_date ?? "", opening_grn_lines: lines };
  const fingerprint = JSON.stringify(payload);
  const reviewFingerprint = JSON.stringify([fingerprint, preview.dataUpdatedAt]);
  let valid = lines.length <= 2000;
  let total = BigInt(0);
  for (const line of lines) {
    const source = data?.pre_cutover_grn_lines.find((item) => item.grn_line_id === line.grn_line_id);
    const qty = units(line.quantity);
    const cost = units(line.unit_cost);
    const max = source ? units(source.net_received_qty) : null;
    if (qty === null || cost === null || max === null || qty <= BigInt(0) ||
      qty > max || qty > BigInt("10000000000") || cost > BigInt("99999999999")) {
      valid = false;
    } else {
      total += (qty * cost + BigInt(500000)) / BigInt(1000000);
    }
  }
  function change(next: Record<string, OpeningGrnLineInput>) {
    setSelected(next);
    setReviewed("");
    setConfirmation("");
  }

  async function activate() {
    if (busy.current || preview.isFetching || preview.isError || !valid || !canManage || !data?.can_activate || reviewed !== reviewFingerprint || confirmation !== "ACTIVATE") return;
    busy.current = true;
    setPending(true);
    setError(null);
    const attempt = JSON.stringify([tenant, fingerprint]);
    const key = attemptKeys.get(attempt) ?? createIdempotencyKey();
    attemptKeys.set(attempt, key);
    try {
      const result = await activateInventoryGl(tenant, payload, key);
      setActivated(result);
      await Promise.all([
        client.invalidateQueries({ queryKey: ["finance", tenant] }),
        client.invalidateQueries({ queryKey: ["inventory", tenant] }),
      ]);
    } catch (err) {
      setError(err);
      setReviewed("");
      setConfirmation("");
      if (err instanceof ApiClientError && err.status === 409) await preview.refetch();
    } finally {
      busy.current = false;
      setPending(false);
    }
  }

  return <Card>
    <CardHeader><CardTitle>Inventory-to-GL cutover</CardTitle></CardHeader>
    <CardContent className="space-y-4">
      <div role="note" className="rounded-lg border border-warning-border bg-warning-subtle p-4 text-sm text-warning-subtle-foreground">
        Activation is one-way. Sales do not yet reduce stock. Seeded GRNI cannot be cleared through supplier bills until 3D-2b.
        Manual journals on 1300, 1310 and 2150 will be blocked. Qualified CA review and Delivery/COGS are required before real business adoption.
      </div>
      <FinanceFeedback error={preview.error || error} fallback="Inventory GL request failed." />
      {preview.isLoading && <p>Loading cutover preview...</p>}
      {(activated || data?.inventory_gl_enabled) ? <p role="status">Inventory GL is active{data?.inventory_gl_cutover_date ? " since " + data.inventory_gl_cutover_date : ""}.{activated && <> {activated.opening_grn_seeded_count} opening-seeded lines, {activated.legacy_unposted_grn_count} legacy-unposted lines. {activated.journal_entry_number ? "Journal " + activated.journal_entry_number : "No opening journal required."}</>}</p> : <>
        <Button className="min-h-[44px]" variant="outline" disabled={pending || preview.isFetching} onClick={() => {
          setReviewed(""); setConfirmation(""); void preview.refetch();
        }}>Refresh readiness</Button>
        {data && <>
          <p>Cutover date {data.expected_cutover_date} ({data.org_timezone}) · {data.functional_currency ?? "Currency unavailable"}</p>
          {data.blockers.length > 0 && <ul className="list-disc space-y-1 pl-5 text-danger">{data.blockers.map((blocker, index) => <li key={index}>{blocker.message}</li>)}</ul>}
          <h3 className="font-semibold">Opening GRNI selection</h3>
          <p className="text-sm text-muted-foreground">Only selected quantities are opening_seeded. Unselected lines will be legacy_unposted. {lines.length} selected of {data.pre_cutover_grn_lines.length} eligible lines.</p>
          <div className="max-h-[32rem] space-y-2 overflow-y-auto">
            {data.pre_cutover_grn_lines.map((line) => {
              const item = selected[line.grn_line_id];
              return <div key={line.grn_line_id} className="rounded-lg border border-border p-3">
                <label className="flex min-h-[44px] items-center gap-3">
                  <input type="checkbox" checked={Boolean(item)} disabled={!canManage || pending} onChange={(event) => {
                    const next = { ...selected };
                    if (event.target.checked) next[line.grn_line_id] = { grn_line_id: line.grn_line_id, quantity: line.net_received_qty, unit_cost: line.unit_cost };
                    else delete next[line.grn_line_id];
                    change(next);
                  }} />
                  {line.grn_number} · {line.sku} · {line.po_number} · {item ? "opening_seeded" : "legacy_unposted"}
                </label>
                <p className="text-sm">Net received {line.net_received_qty} · Original cost {line.currency} {line.unit_cost}</p>
                {item && <div className="grid gap-3 sm:grid-cols-2">
                  {(["quantity", "unit_cost"] as const).map((field) => <Label key={field}>{field === "quantity" ? "Quantity" : "Unit cost"}
                    <Input className="min-h-[44px]" inputMode="decimal" value={item[field]} disabled={!canManage || pending} onChange={(event) =>
                      change({ ...selected, [line.grn_line_id]: { ...item, [field]: event.target.value } })} />
                  </Label>)}
                </div>}
              </div>;
            })}
          </div>
          {lines.filter((line) => !data.pre_cutover_grn_lines.some((item) => item.grn_line_id === line.grn_line_id)).map((line) =>
            <div key={line.grn_line_id} className="flex flex-wrap items-center gap-3 rounded-lg border border-border p-3 text-sm">
              <p>GRN line {line.grn_line_id} is no longer eligible. Selected quantity {line.quantity}, cost {line.unit_cost}.</p>
              <Button className="min-h-[44px]" variant="outline" disabled={pending || !canManage} onClick={() => {
                const next = { ...selected };
                delete next[line.grn_line_id];
                change(next);
              }}>Remove unavailable line</Button>
            </div>
          )}
          {!valid && <p role="alert" className="text-danger">Select at most 2000 valid lines, with positive quantity up to net received and nonnegative cost, each with up to four decimal places.</p>}
          <Button className="min-h-[44px]" disabled={!valid || pending || preview.isFetching || preview.isError} onClick={() => { setReviewed(reviewFingerprint); setConfirmation(""); }}>Review selected cutover preview</Button>
          {reviewed === reviewFingerprint && valid && <div className="space-y-3">
            <p className="text-sm text-muted-foreground">Selection-specific preview. Activation recalculates readiness and balances on the server.</p>
            <div className="overflow-x-auto"><table className="w-full text-sm">
              <thead><tr>{["Account", "Current", "Target", "Delta"].map((label) => <th key={label} scope="col" className="p-2 text-left">{label}</th>)}</tr></thead>
              <tbody>{Object.entries(data.accounts).map(([name, account]) => {
                const isGrni = name === "grni";
                const uncertain = data.blockers.some((b) => ["incomplete_wac_exists", "negative_balance_exists", "in_transit_missing_cost", "currency_mismatch_functional_gl"].includes(b.code));
                return <tr key={name} className="border-t border-border">
                  <th scope="row" className="p-2 text-left">{account.account_code} {account.account_name}</th>
                  <td className="p-2">{account.current_gl_balance}</td>
                  <td className="p-2">{uncertain ? "Unavailable" : isGrni ? formatCents(total) : account.target_value}</td>
                  <td className="p-2">{uncertain ? "Unavailable" : isGrni ? formatCents(total - signedCents(account.current_gl_balance)) : account.delta_amount}</td>
                </tr>;
              })}</tbody>
            </table></div>
            {canManage && data.can_activate && <>
              <Label htmlFor="cutover-confirm">Type ACTIVATE to confirm irreversible activation</Label>
              <Input id="cutover-confirm" className="min-h-[44px]" value={confirmation} disabled={pending} onChange={(event) => setConfirmation(event.target.value)} />
              <Button variant="danger" className="min-h-[44px]" disabled={pending || preview.isFetching || preview.isError || confirmation !== "ACTIVATE"} onClick={() => void activate()}>{pending ? "Activating..." : "Activate inventory GL"}</Button>
            </>}
          </div>}
        </>}
      </>}
    </CardContent>
  </Card>;
}
