"use client";

import { ErrorState } from "@/components/dashboard/error-state";
import { PageHeader } from "@/components/dashboard/page-header";
import { PlatformIcon } from "@/components/dashboard/platform-icon";
import { TicketStatusBadge } from "@/components/dashboard/status-badge";
import { Skeleton } from "@/components/ui/skeleton";
import { useIntegrations } from "@/lib/api/queries";
import { formatRelativeTime } from "@/lib/format";

const CHANNELS = [
  {
    provider: "gmail",
    name: "Gmail",
    description: "Polls the support label and sends threaded email replies.",
  },
  {
    provider: "slack",
    name: "Slack",
    description: "Listens to support channels and posts review cards.",
  },
  {
    provider: "webhook",
    name: "Webhook",
    description: "Receives signed requests from custom apps and helpdesks.",
  },
];

export default function ChannelsPage() {
  const integrations = useIntegrations();
  const rows = integrations.data?.integrations ?? [];
  return (
    <div className="space-y-6">
      <PageHeader
        title="Channels"
        description="Status of channels configured for this workspace."
      />
      {integrations.isError ? (
        <ErrorState
          message={integrations.error.message}
          onRetry={() => integrations.refetch()}
        />
      ) : integrations.isPending ? (
        <Skeleton className="h-64 rounded-xl" />
      ) : (
        <section
          className="dashboard-panel channels-panel"
          aria-label="Channels"
        >
          <div className="channels-table-wrap">
            <table className="channels-table">
              <caption className="sr-only">
                Workspace channel connections
              </caption>
              <thead>
                <tr>
                  <th scope="col">Channel</th>
                  <th scope="col">Status</th>
                  <th scope="col">Last updated</th>
                </tr>
              </thead>
              <tbody>
                {CHANNELS.map((channel) => {
                  const item = rows.find(
                    (row) => row.provider === channel.provider,
                  );
                  const status =
                    item?.status === "active"
                      ? "Connected"
                      : item?.last_error
                        ? "Needs attention"
                        : "Not connected";
                  return (
                    <tr key={channel.provider}>
                      <td data-label="Channel">
                        <div className="channel-identity">
                          <PlatformIcon platform={channel.provider} />
                          <div className="channel-copy">
                            <h2>{channel.name}</h2>
                            <p>{channel.description}</p>
                            {item?.external_name && (
                              <p className="channel-account">
                                Account: {item.external_name}
                              </p>
                            )}
                            {item?.scopes?.length ? (
                              <details className="channel-scopes">
                                <summary>
                                  View scopes ({item.scopes.length})
                                </summary>
                                <p>{item.scopes.join(", ")}</p>
                              </details>
                            ) : null}
                          </div>
                        </div>
                      </td>
                      <td data-label="Status">
                        <TicketStatusBadge status={status} />
                      </td>
                      <td data-label="Last updated" className="channel-updated">
                        {item?.updated_at ? (
                          <time
                            dateTime={item.updated_at}
                            title={new Date(item.updated_at).toLocaleString()}
                          >
                            {formatRelativeTime(item.updated_at)}
                          </time>
                        ) : (
                          "No activity available"
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
