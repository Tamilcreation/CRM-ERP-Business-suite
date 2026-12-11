"use client";

import { useEffect, useRef, useState } from "react";
import type { Deal, Stage } from "@/services/deals";
import { Button } from "@/components/ui/button";

export function DealClose({ deal, stages, outcome, close, submit, pending }: {
  deal: Deal; stages: Stage[]; outcome: "won" | "lost"; close: () => void;
  submit: (stage: string, reason: string) => Promise<void>; pending: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [reason, setReason] = useState("");
  const [target, setTarget] = useState(stages.find((stage) => stage.is_closed && stage.is_won === (outcome === "won"))?.id ?? "");
  const title = outcome === "won" ? "Close Won" : "Close Lost";
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  return <dialog ref={dialog} aria-label={title} className="crm-surface w-full max-w-md" onCancel={close}>
    <form className="space-y-3" onSubmit={(event) => {
      event.preventDefault();
      void submit(target, reason.trim());
    }}>
      <h2 className="text-lg font-semibold">{title}</h2>
      <p>{deal.title}</p>
      <label className="block">Stage <select className="crm-select" value={target} onChange={(event) => setTarget(event.target.value)} required>
        <option value="">Choose a stage</option>
        {stages.filter((stage) => stage.is_closed && stage.is_won === (outcome === "won")).map((stage) => <option key={stage.id} value={stage.id}>{stage.name}</option>)}
      </select></label>
      <label className="block">Win/loss reason <textarea className="crm-select w-full" required maxLength={255} value={reason} onChange={(event) => setReason(event.target.value)} /></label>
      <Button type="button" variant="outline" onClick={close}>Cancel</Button>{" "}
      <Button disabled={!target || reason.trim().length < 3 || pending}>{title}</Button>
    </form>
  </dialog>;
}

