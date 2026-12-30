"use client";
import { ErrorState } from "@/components/dashboard/error-state";
import { PageHeader } from "@/components/dashboard/page-header";
import { TicketStatusBadge } from "@/components/dashboard/status-badge";
import { Skeleton } from "@/components/ui/skeleton";
import { useIntegrations } from "@/lib/api/queries";
import { formatRelativeTime } from "@/lib/format";

const CHANNELS = [
  { provider: "gmail", name: "Gmail", description: "Polls the support label and sends threaded email replies." },
  { provider: "slack", name: "Slack", description: "Listens to support channels and posts review cards." },
  { provider: "webhook", name: "Webhook", description: "Receives signed requests from custom apps and helpdesks." },
];
export default function ChannelsPage() {
  const integrations = useIntegrations(); const rows = integrations.data?.integrations ?? [];
  return <div className="space-y-6"><PageHeader title="Channels" description="Status of channels configured for this workspace." />
    {integrations.isError && <ErrorState message={integrations.error.message} onRetry={() => integrations.refetch()} />}
    {integrations.isPending ? <Skeleton className="h-64 rounded-xl" /> : <section className="dashboard-panel" aria-label="Channels"><div className="divide-y">{CHANNELS.map(channel => { const item = rows.find(row => row.provider === channel.provider); const status = item?.status === "active" ? "Connected" : item?.last_error ? "Needs attention" : "Not connected"; return <div className="dashboard-connector-row" key={channel.provider}><div><h2>{channel.name}</h2><p className="text-sm text-muted-foreground">{channel.description}</p>{item?.external_name && <p className="text-xs text-muted-foreground">Account: {item.external_name}</p>}{item?.scopes?.length ? <p className="text-xs text-muted-foreground">Scopes: {item.scopes.join(", ")}</p> : null}</div><TicketStatusBadge status={status} /><span className="text-xs text-muted-foreground" title={item?.updated_at ? new Date(item.updated_at).toLocaleString() : undefined}>{item?.updated_at ? `Updated ${formatRelativeTime(item.updated_at)}` : "No activity available"}</span></div>; })}</div></section>}
  </div>;
}
