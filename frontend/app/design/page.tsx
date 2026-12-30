import { notFound } from "next/navigation";
import { PageHeader } from "@/components/dashboard/page-header";
import { TicketStatusBadge, UrgencyBadge } from "@/components/dashboard/status-badge";

export default function DesignPage() {
  if (process.env.NODE_ENV === "production") notFound();
  return <div className="dashboard-shell"><main id="main-content" className="dashboard-main"><div className="dashboard-content space-y-6"><PageHeader title="Dashboard design" description="Development component preview." /><section className="dashboard-stat-strip">{["Waiting for review", "Tickets", "Auto-sent", "Estimated cost"].map((label, i) => <div className="dashboard-stat" key={label}><p>{label}</p><strong>{["12", "321", "42%", "$2.14"][i]}</strong><small>Example data</small></div>)}</section><section className="dashboard-panel space-y-4"><h2>Statuses</h2><div className="flex flex-wrap gap-4">{["human_review", "sent", "failed", "processing", "needs_human_reply"].map(status => <TicketStatusBadge key={status} status={status} />)}</div><div className="flex gap-4">{["high", "medium", "low"].map(urgency => <UrgencyBadge key={urgency} urgency={urgency} />)}</div><p className="dashboard-callout">Example callout</p></section></div></main></div>;
}
