"use client";

import { Plus, Trash2 } from "lucide-react";

import {
  computeJournalTotalsExact,
} from "@/components/finance/finance-helpers";
import { formatMoney } from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import type { AccountRead } from "@/types/finance";

export interface JournalDraftLine {
  key: string;
  account_id: string;
  debit_amount: string;
  credit_amount: string;
  memo: string;
}

export function createEmptyJournalLine(suffix: string): JournalDraftLine {
  return {
    key: suffix,
    account_id: "",
    debit_amount: "",
    credit_amount: "",
    memo: "",
  };
}

export interface JournalLinesEditorProps {
  lines: JournalDraftLine[];
  leafAccounts: AccountRead[];
  currency: string;
  disabled?: boolean;
  onChange: (next: JournalDraftLine[]) => void;
}

export function JournalLinesEditor({
  lines,
  leafAccounts,
  currency,
  disabled = false,
  onChange,
}: JournalLinesEditorProps) {
  const balance = computeJournalTotalsExact(lines);

  function updateLine(idx: number, patch: Partial<JournalDraftLine>) {
    const next = lines.map((ln, i) => (i === idx ? { ...ln, ...patch } : ln));
    onChange(next);
  }

  function addLine() {
    if (lines.length >= 200) return;
    onChange([
      ...lines,
      createEmptyJournalLine(`ln-${Date.now()}-${lines.length + 1}`),
    ]);
  }

  function removeLine(idx: number) {
    if (lines.length <= 1) return;
    onChange(lines.filter((_, i) => i !== idx));
  }

  return (
    <div className="space-y-4">
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full min-w-[700px] text-left text-sm">
          <thead className="border-b border-border bg-surface-subtle text-xs font-medium uppercase tracking-wide text-muted-foreground">
            <tr>
              <th className="w-10 px-3 py-2.5">#</th>
              <th className="min-w-[220px] px-3 py-2.5">Account (Leaf)</th>
              <th className="w-36 px-3 py-2.5">Debit</th>
              <th className="w-36 px-3 py-2.5">Credit</th>
              <th className="min-w-[160px] px-3 py-2.5">Memo</th>
              {!disabled ? <th className="w-12 px-3 py-2.5" /> : null}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {lines.map((ln, idx) => (
              <tr key={ln.key}>
                <td className="px-3 py-2 tabular-nums text-muted-foreground">
                  {idx + 1}
                </td>
                <td className="px-3 py-2">
                  <Select
                    aria-label={`Line ${idx + 1} account`}
                    value={ln.account_id}
                    disabled={disabled}
                    onChange={(e) =>
                      updateLine(idx, { account_id: e.target.value })
                    }
                    className="min-h-[44px] w-full sm:min-h-0"
                  >
                    <option value="">Select leaf account...</option>
                    {leafAccounts.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.code} — {a.name}
                      </option>
                    ))}
                  </Select>
                </td>
                <td className="px-3 py-2">
                  <Input
                    aria-label={`Line ${idx + 1} debit`}
                    inputMode="decimal"
                    placeholder="0.00"
                    value={ln.debit_amount}
                    disabled={disabled}
                    onChange={(e) =>
                      updateLine(idx, {
                        debit_amount: e.target.value,
                        ...(e.target.value.trim() ? { credit_amount: "" } : {}),
                      })
                    }
                    className="min-h-[44px] text-right tabular-nums sm:min-h-0"
                  />
                </td>
                <td className="px-3 py-2">
                  <Input
                    aria-label={`Line ${idx + 1} credit`}
                    inputMode="decimal"
                    placeholder="0.00"
                    value={ln.credit_amount}
                    disabled={disabled}
                    onChange={(e) =>
                      updateLine(idx, {
                        credit_amount: e.target.value,
                        ...(e.target.value.trim() ? { debit_amount: "" } : {}),
                      })
                    }
                    className="min-h-[44px] text-right tabular-nums sm:min-h-0"
                  />
                </td>
                <td className="px-3 py-2">
                  <Input
                    aria-label={`Line ${idx + 1} memo`}
                    placeholder="Optional memo"
                    maxLength={255}
                    value={ln.memo}
                    disabled={disabled}
                    onChange={(e) => updateLine(idx, { memo: e.target.value })}
                    className="min-h-[44px] sm:min-h-0"
                  />
                </td>
                {!disabled ? (
                  <td className="px-3 py-2 text-right">
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      className="min-h-[44px] sm:min-h-0"
                      aria-label={`Remove line ${idx + 1}`}
                      disabled={lines.length <= 1}
                      onClick={() => removeLine(idx)}
                    >
                      <Trash2 className="h-4 w-4 text-muted-foreground" />
                    </Button>
                  </td>
                ) : null}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-border bg-surface-subtle p-4">
        <div className="flex flex-wrap items-center gap-3">
          {!disabled ? (
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="min-h-[44px] sm:min-h-0"
              disabled={lines.length >= 200}
              onClick={addLine}
            >
              <Plus className="mr-1.5 h-3.5 w-3.5" />
              Add Line ({lines.length}/200)
            </Button>
          ) : null}
          <Badge variant={balance.isBalanced ? "success" : "warning"}>
            {balance.isBalanced ? "Balanced" : "Unbalanced Draft"}
          </Badge>
          {balance.hasInvalidAmount ? (
            <span className="text-xs text-danger">
              Use non-negative amounts with at most 2 decimals.
            </span>
          ) : null}
          {balance.hasLineOverflow ? (
            <span className="text-xs text-danger">
              Line amount exceeds maximum (9,999,999,999,999.99).
            </span>
          ) : null}
          {balance.hasTotalOverflow ? (
            <span className="text-xs text-danger">
              Journal total exceeds maximum (999,999,999,999,999.99).
            </span>
          ) : null}
          {balance.hasDualOrZeroLine ? (
            <span className="text-xs text-warning">
              Each line must have exactly one positive debit or credit.
            </span>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-6 text-sm tabular-nums">
          <div>
            <span className="text-xs text-muted-foreground">Total Debit</span>
            <p className="font-semibold text-foreground">
              {formatMoney(balance.totalDebit, currency)}
            </p>
          </div>
          <div>
            <span className="text-xs text-muted-foreground">Total Credit</span>
            <p className="font-semibold text-foreground">
              {formatMoney(balance.totalCredit, currency)}
            </p>
          </div>
          <div>
            <span className="text-xs text-muted-foreground">Difference</span>
            <p
              className={
                balance.differenceCents === BigInt(0)
                  ? "font-semibold text-success"
                  : "font-semibold text-danger"
              }
            >
              {formatMoney(balance.difference, currency)}
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
