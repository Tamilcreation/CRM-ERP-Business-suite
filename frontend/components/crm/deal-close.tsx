"use client";

import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import type { Deal, Stage } from "@/services/deals";

export function DealClose({
  deal,
  stages,
  outcome,
  close,
  submit,
  pending,
}: {
  deal: Deal;
  stages: Stage[];
  outcome: "won" | "lost";
  close: () => void;
  submit: (stage: string, reason: string) => Promise<void>;
  pending: boolean;
}) {
  const stageId = useId();
  const reasonId = useId();
  const [reason, setReason] = useState("");
  const closedStages = stages.filter(
    (stage) => stage.is_closed && stage.is_won === (outcome === "won")
  );
  const [target, setTarget] = useState(closedStages[0]?.id ?? "");
  const title = outcome === "won" ? "Close Won" : "Close Lost";

  return (
    <Modal
      open
      onClose={() => {
        if (!pending) close();
      }}
      title={title}
      description={deal.title}
      className="max-w-md"
    >
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (!target || reason.trim().length < 3 || pending) return;
          void submit(target, reason.trim());
        }}
      >
        <div className="space-y-1.5">
          <Label htmlFor={stageId}>Stage</Label>
          <Select
            id={stageId}
            value={target}
            onChange={(event) => setTarget(event.target.value)}
            required
          >
            <option value="">Choose a stage</option>
            {closedStages.map((stage) => (
              <option key={stage.id} value={stage.id}>
                {stage.name}
              </option>
            ))}
          </Select>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor={reasonId}>Win/loss reason</Label>
          <textarea
            id={reasonId}
            required
            minLength={3}
            maxLength={255}
            rows={3}
            value={reason}
            placeholder="Summarize why this deal was closed (minimum 3 characters)"
            onChange={(event) => setReason(event.target.value)}
            className="flex w-full rounded-md border border-border-strong bg-surface px-3 py-2 text-sm text-foreground shadow-card transition-[border-color,box-shadow] duration-150 placeholder:text-muted-foreground focus-visible:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-card disabled:cursor-not-allowed disabled:bg-surface-subtle disabled:opacity-60"
          />
          <p className="type-supporting">Minimum 3 characters required.</p>
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border pt-3">
          <Button type="button" variant="outline" onClick={close} disabled={pending}>
            Cancel
          </Button>
          <Button
            type="submit"
            variant={outcome === "lost" ? "danger" : "primary"}
            disabled={!target || reason.trim().length < 3 || pending}
          >
            {title}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
