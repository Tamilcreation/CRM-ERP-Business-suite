import { ErrorState } from "@/components/ui/error-state";
import { ApiClientError } from "@/services/api-client";

export function DealFeedback({ error, reload }: { error: unknown; reload?: () => void }) {
  if (!(error instanceof ApiClientError)) return null;
  return (
    <ErrorState
      title=""
      message={error.message}
      onRetry={error.status === 409 ? reload : undefined}
      retryLabel="Reload"
    />
  );
}
