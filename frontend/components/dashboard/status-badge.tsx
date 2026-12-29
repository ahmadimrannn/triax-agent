import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Flame,
  HelpCircle,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

export function UrgencyBadge({ urgency }: { urgency: string }) {
  const u = urgency.toLowerCase();
  if (u === "critical") {
    return (
      <Badge variant="destructive" className="gap-1">
        <Flame className="size-3" aria-hidden="true" />
        Critical
      </Badge>
    );
  }
  if (u === "high") {
    return (
      <Badge className="gap-1 border-status-warning/30 bg-status-warning/15 text-status-warning hover:bg-status-warning/20">
        <AlertTriangle className="size-3" aria-hidden="true" />
        High
      </Badge>
    );
  }
  if (u === "medium") {
    return (
      <Badge variant="secondary" className="gap-1">
        <Clock className="size-3" aria-hidden="true" />
        Medium
      </Badge>
    );
  }
  return (
    <Badge variant="outline" className="gap-1 text-muted-foreground">
      Low
    </Badge>
  );
}

export function GroundingBadge({ status }: { status: string | null | undefined }) {
  if (status === "grounded") {
    return (
      <Badge className="gap-1 border-status-success/30 bg-status-success/15 text-status-success hover:bg-status-success/20">
        <CheckCircle2 className="size-3" aria-hidden="true" />
        Grounded
      </Badge>
    );
  }
  if (status === "partial") {
    return (
      <Badge className="gap-1 border-status-warning/30 bg-status-warning/15 text-status-warning hover:bg-status-warning/20">
        <AlertTriangle className="size-3" aria-hidden="true" />
        Partial
      </Badge>
    );
  }
  return (
    <Badge variant="outline" className="gap-1 text-muted-foreground">
      <HelpCircle className="size-3" aria-hidden="true" />
      Insufficient evidence
    </Badge>
  );
}

export function TicketStatusBadge({ status }: { status: string }) {
  const s = status.toLowerCase();
  if (s === "approved" || s === "auto_sent" || s === "sent" || s === "resolved") {
    return (
      <Badge className="gap-1 border-status-success/30 bg-status-success/15 text-status-success">
        <CheckCircle2 className="size-3" aria-hidden="true" />
        {status.replaceAll("_", " ")}
      </Badge>
    );
  }
  if (s === "rejected") {
    return (
      <Badge variant="destructive" className="gap-1">
        <XCircle className="size-3" aria-hidden="true" />
        Rejected
      </Badge>
    );
  }
  if (s === "drafted" || s === "human_review" || s === "pending") {
    return (
      <Badge className="gap-1 border-status-warning/30 bg-status-warning/15 text-status-warning">
        <ShieldAlert className="size-3" aria-hidden="true" />
        Needs review
      </Badge>
    );
  }
  return (
    <Badge variant="secondary" className={cn("capitalize")}>
      {status}
    </Badge>
  );
}
