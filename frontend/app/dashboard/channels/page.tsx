"use client";

import { CheckCircle2, Mail, MessageSquare, Webhook, XCircle } from "lucide-react";
import { ErrorState } from "@/components/dashboard/error-state";
import { PageHeader } from "@/components/dashboard/page-header";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useIntegrations } from "@/lib/api/queries";
import { formatDateTime } from "@/lib/format";

const CHANNELS = [
  {
    provider: "gmail",
    name: "Gmail",
    description: "Polls support label and sends threaded email replies.",
    icon: Mail,
  },
  {
    provider: "slack",
    name: "Slack",
    description: "Listens to support channels and posts Block Kit review cards.",
    icon: MessageSquare,
  },
  {
    provider: "webhook",
    name: "Webhook",
    description: "HMAC-signed JSON webhook for custom apps and helpdesks.",
    icon: Webhook,
  },
];

export default function ChannelsPage() {
  const integrations = useIntegrations();
  const rows = integrations.data?.integrations ?? [];

  return (
    <div className="space-y-6">
      <PageHeader
        title="Channels"
        description="Read-only status of inbound and outbound channels configured for your workspace."
      />

      {integrations.isError && (
        <ErrorState message={integrations.error.message} onRetry={() => integrations.refetch()} />
      )}

      {integrations.isPending ? (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          <Skeleton className="h-44 rounded-xl" />
          <Skeleton className="h-44 rounded-xl" />
          <Skeleton className="h-44 rounded-xl" />
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          {CHANNELS.map((ch) => {
            const Icon = ch.icon;
            const match = rows.find((r) => r.provider === ch.provider);
            const active = match?.status === "active";

            return (
              <Card key={ch.provider}>
                <CardHeader className="flex flex-row items-start justify-between gap-3">
                  <div className="flex items-center gap-2.5">
                    <div className="flex size-9 items-center justify-center rounded-lg border bg-muted/50">
                      <Icon className="size-4 text-primary" aria-hidden="true" />
                    </div>
                    <div>
                      <CardTitle className="text-base">{ch.name}</CardTitle>
                      <CardDescription className="text-xs">{ch.description}</CardDescription>
                    </div>
                  </div>
                </CardHeader>
                <CardContent className="space-y-3 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="text-muted-foreground">Status</span>
                    {active ? (
                      <Badge className="gap-1 border-status-success/30 bg-status-success/15 text-status-success">
                        <CheckCircle2 className="size-3" aria-hidden="true" />
                        Connected
                      </Badge>
                    ) : (
                      <Badge variant="outline" className="gap-1 text-muted-foreground">
                        <XCircle className="size-3" aria-hidden="true" />
                        Not connected
                      </Badge>
                    )}
                  </div>
                  {match?.external_name && (
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-muted-foreground">Account</span>
                      <span className="truncate font-mono">{match.external_name}</span>
                    </div>
                  )}
                  {match?.updated_at && (
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-muted-foreground">Updated</span>
                      <span>{formatDateTime(match.updated_at)}</span>
                    </div>
                  )}
                  {(match?.scopes?.length ?? 0) > 0 && (
                    <div className="flex flex-wrap gap-1 pt-1">
                      {match?.scopes?.map((s) => (
                        <Badge key={s} variant="secondary" className="font-mono text-[10px]">
                          {s.split("/").pop()}
                        </Badge>
                      ))}
                    </div>
                  )}
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
