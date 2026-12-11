import { X } from "lucide-react";

import type { CrmTag } from "@/types/crm";

export function CrmStatusBadge({
  status,
  context = "record",
}: {
  status: string;
  context?: string;
}) {
  const normalized = status.toLowerCase();
  return (
    <span
      className="crm-status-badge"
      data-status={normalized}
      aria-label={`${context} status: ${normalized}`}
    >
      {normalized}
    </span>
  );
}

export function CrmTagChip({
  tag,
  onRemove,
  removeDisabled = false,
}: {
  tag: CrmTag;
  onRemove?: () => void;
  removeDisabled?: boolean;
}) {
  return (
    <span
      className="crm-tag-chip gap-1"
      data-color={tag.color.toLowerCase()}
      aria-label={`Tag: ${tag.name}`}
    >
      <span>{tag.name}</span>
      {onRemove ? (
        <button
          type="button"
          onClick={onRemove}
          disabled={removeDisabled}
          aria-label={`Remove tag ${tag.name}`}
          className="crm-focus-ring inline-flex h-4 w-4 items-center justify-center rounded-full hover:bg-black/10 disabled:opacity-50 dark:hover:bg-white/10"
        >
          <X className="h-3 w-3" aria-hidden="true" />
        </button>
      ) : null}
    </span>
  );
}
