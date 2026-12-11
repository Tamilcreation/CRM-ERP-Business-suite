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

export function CrmTagChip({ tag }: { tag: CrmTag }) {
  return (
    <span
      className="crm-tag-chip"
      data-color={tag.color.toLowerCase()}
      aria-label={`Tag: ${tag.name}`}
    >
      {tag.name}
    </span>
  );
}
