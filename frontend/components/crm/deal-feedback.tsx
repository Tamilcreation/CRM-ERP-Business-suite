import { ApiClientError } from "@/services/api-client";
import { Button } from "@/components/ui/button";

export function DealFeedback({ error, reload }: { error: unknown; reload?: () => void }) {
  if (!(error instanceof ApiClientError)) return null;
  return (
    <div className="crm-panel space-y-2" role="alert">
      <p>{error.message}</p>
      {error.status === 409 && reload && <Button type="button" onClick={reload}>Reload</Button>}
    </div>
  );
}

