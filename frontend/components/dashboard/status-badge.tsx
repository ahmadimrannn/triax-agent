import { cn } from "@/lib/utils";

export function UrgencyBadge({ urgency }: { urgency: string }) {
  const value = urgency.toLowerCase();
  return (
    <span
      className={cn(
        "dashboard-priority",
        (value === "high" || value === "critical") && "dashboard-priority-high",
        value === "medium" && "dashboard-priority-medium",
        value === "low" && "dashboard-priority-low",
      )}
    >
      {urgency}
    </span>
  );
}
export function GroundingBadge({
  status,
}: {
  status: string | null | undefined;
}) {
  return (
    <span className="text-muted-foreground">
      {status === "grounded"
        ? "Grounded"
        : status === "partial"
          ? "Partial"
          : "Insufficient evidence"}
    </span>
  );
}
export function TicketStatusBadge({ status }: { status: string }) {
  const value = status.toLowerCase();
  const kind = [
    "sent",
    "auto_sent",
    "resolved",
    "approved",
    "connected",
    "active",
    "passed",
  ].includes(value)
    ? "sent"
    : [
          "failed",
          "send_failed",
          "rejected",
          "error",
          "needs attention",
        ].includes(value)
      ? "failed"
      : ["human_review", "pending", "held", "held_connector"].includes(value)
        ? "held"
        : ["needs_human_reply", "partially_resolved"].includes(value)
          ? "human"
          : "draft";
  const label =
    value === "human_review" ? "Needs review" : status.replaceAll("_", " ");
  return (
    <span
      className={cn(
        "dashboard-status",
        "dashboard-status-badge",
        `dashboard-status-badge-${kind}`,
      )}
    >
      <span
        aria-hidden="true"
        className={cn("dashboard-status-dot", `dashboard-status-${kind}`)}
      />
      {label}
    </span>
  );
}
