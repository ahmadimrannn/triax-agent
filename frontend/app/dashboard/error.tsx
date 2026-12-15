"use client";

import { ErrorState } from "@/components/dashboard/error-state";

export default function DashboardError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="py-8">
      <ErrorState
        title="Something went wrong"
        message={error.message || "Unexpected error loading dashboard."}
        onRetry={reset}
      />
    </div>
  );
}
