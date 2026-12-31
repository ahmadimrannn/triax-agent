"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  apiClient,
  type ConnectorInfo,
  type ConnectorSettings,
} from "@/lib/api/client";
import { TicketStatusBadge } from "@/components/dashboard/status-badge";
import { PlatformIcon } from "@/components/dashboard/platform-icon";
import { AgeLabel } from "@/components/dashboard/primitives";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { AppSelect } from "@/components/ui/app-select";

type Provider = "shopify" | "stripe" | "hubspot" | "ship24";

export function CommerceConnectors({
  connectors,
  refresh,
}: {
  connectors: ConnectorInfo[];
  refresh: () => void;
}) {
  const [provider, setProvider] = useState<Provider>("shopify");
  const [name, setName] = useState("");
  const [shop, setShop] = useState("");
  const [fullHistory, setFullHistory] = useState(false);
  const [secret, setSecret] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState("");
  const [noteIds, setNoteIds] = useState<Record<string, string>>({});
  const [plan, setPlan] = useState("");
  const [vip, setVip] = useState("");
  const [threshold, setThreshold] = useState("");
  const [vipPlans, setVipPlans] = useState("");
  const pending = useQuery({
    queryKey: ["crm-writebacks"],
    queryFn: apiClient.crmWritebacks,
  });
  const properties = useQuery({
    queryKey: ["hubspot-properties", selected],
    queryFn: () => apiClient.hubspotProperties(selected),
    enabled: !!selected,
  });
  const items = connectors.filter(
    (item) => !["rest", "sql"].includes(item.kind),
  );

  async function create() {
    setBusy(true);
    setError("");
    try {
      const config =
        provider === "shopify"
          ? { shop, request_full_history: fullHistory }
          : provider === "hubspot"
            ? { property_mapping: {}, vip_rules: {} }
            : {};
      const settings: ConnectorSettings = {
        name,
        kind: provider,
        config,
        allowed_fields: [],
        enabled: false,
      };
      const result = await apiClient.createConnector(settings);
      if (provider === "stripe" || provider === "ship24") {
        await apiClient.saveConnectorCredentials(
          result.id,
          provider === "stripe"
            ? { restricted_key: secret }
            : { api_key: secret },
        );
        await apiClient.updateConnector(result.id, {
          ...settings,
          enabled: true,
        });
        setSecret("");
        refresh();
      } else {
        const auth = await apiClient.startProviderConnect(provider, result.id);
        window.location.assign(auth.authorize_url);
      }
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not connect provider.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function saveMapping() {
    const item = items.find((entry) => entry.id === selected);
    if (!item) return;
    try {
      const mapping = { ...(plan ? { plan } : {}), ...(vip ? { vip } : {}) };
      const rules = {
        ...(vip ? { vip_property: true } : {}),
        ...(vipPlans.trim()
          ? {
              plans: vipPlans
                .split(",")
                .map((x) => x.trim())
                .filter(Boolean),
            }
          : {}),
        ...(threshold.trim() ? { closed_won_threshold: threshold.trim() } : {}),
      };
      await apiClient.updateConnector(item.id, {
        name: item.name,
        kind: "hubspot",
        enabled: item.enabled,
        allowed_fields: [],
        config: { ...item.config, property_mapping: mapping, vip_rules: rules },
      });
      setError("");
      refresh();
    } catch {
      setError("Could not save HubSpot property mapping.");
    }
  }

  return (
    <Card id="connector-provider" className="commerce-connectors">
      <CardHeader>
        <CardTitle>Commerce and CRM</CardTitle>
        <p className="text-sm text-muted-foreground">
          Connect a provider to give Triax access to the customer information it
          needs.
        </p>
      </CardHeader>
      <CardContent className="space-y-4">
        {items.map((item) => (
          <div key={item.id} className="space-y-2 border-b py-4 text-sm">
            <div className="flex flex-wrap items-center gap-4">
              <span className="provider-connected-name">
                <PlatformIcon platform={item.kind} />
                <span className="text-base">{item.name}</span>
              </span>
              <span className="text-muted-foreground">{item.kind}</span>
              <TicketStatusBadge
                status={
                  !item.enabled
                    ? "Not connected"
                    : item.health === "unhealthy"
                      ? "Needs attention"
                      : "Connected"
                }
              />
              {item.last_call && (
                <span className="text-muted-foreground">
                  Last activity <AgeLabel date={item.last_call} />
                </span>
              )}
            </div>
            {item.enabled && item.health === "unhealthy" && (
              <p role="alert">
                This connection needs attention. Tickets requiring it are held
                for review.
              </p>
            )}
            {(item.kind === "shopify" || item.kind === "hubspot") && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  void apiClient
                    .startProviderConnect(
                      item.kind as "shopify" | "hubspot",
                      item.id,
                    )
                    .then(
                      (v) => window.location.assign(v.authorize_url),
                      () => setError("Could not start authorization."),
                    );
                }}
              >
                Reconnect
              </Button>
            )}
            {item.kind === "hubspot" && item.enabled && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  const mapping = (item.config.property_mapping ||
                    {}) as Record<string, string>;
                  const rules = (item.config.vip_rules || {}) as {
                    plans?: string[];
                    closed_won_threshold?: string;
                  };
                  setPlan(mapping.plan || "");
                  setVip(mapping.vip || "");
                  setVipPlans((rules.plans || []).join(", "));
                  setThreshold(String(rules.closed_won_threshold ?? ""));
                  setSelected(item.id);
                }}
              >
                Map properties
              </Button>
            )}
          </div>
        ))}
        <div className="connector-field">
          <span>Provider</span>
          <AppSelect
            label="Provider"
            value={provider}
            onChange={(value) => setProvider(value as Provider)}
            options={[
              { value: "shopify", label: "Shopify" },
              { value: "stripe", label: "Stripe" },
              { value: "hubspot", label: "HubSpot" },
              { value: "ship24", label: "Ship24" },
            ].map((option) => ({
              ...option,
              icon: <PlatformIcon platform={option.value} />,
            }))}
          />
        </div>
        <label className="connector-field">
          Connection name
          <Input
            placeholder="For example, My store"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        {provider === "shopify" && (
          <>
            <label className="connector-field">
              Shop domain
              <Input
                placeholder="your-store.myshopify.com"
                value={shop}
                onChange={(e) => setShop(e.target.value)}
              />
            </label>
            <label className="block text-sm">
              <input
                type="checkbox"
                checked={fullHistory}
                onChange={(e) => setFullHistory(e.target.checked)}
              />{" "}
              Request full order history
            </label>
            <p className="text-sm">
              Leave this off unless the app has access to older orders. For
              partner apps, Shopify may require a separate “Read all orders”
              access request before the scope appears. Public apps also need
              protected customer data approval.
            </p>
          </>
        )}
        {(provider === "stripe" || provider === "ship24") && (
          <label className="connector-field">
            API key
            <Input
              type="password"
              autoComplete="off"
              placeholder={
                provider === "stripe"
                  ? "Restricted key (rk_)"
                  : "Ship24 API key"
              }
              value={secret}
              onChange={(e) => setSecret(e.target.value)}
            />
          </label>
        )}
        <Button
          disabled={
            busy ||
            !name ||
            (provider === "shopify" && !shop) ||
            ((provider === "stripe" || provider === "ship24") && !secret)
          }
          onClick={() => {
            void create();
          }}
        >
          Connect
        </Button>
        {selected && (
          <div className="space-y-2 rounded-md border p-3">
            <p className="font-medium">HubSpot property mapping</p>
            {properties.isError && (
              <p role="alert">Could not load properties.</p>
            )}
            <div className="connector-field">
              <span>Plan</span>
              <AppSelect
                label="Plan"
                value={plan}
                onChange={setPlan}
                options={[
                  { value: "", label: "Not mapped" },
                  ...(properties.data?.properties ?? []).map((p) => ({
                    value: p.name,
                    label: p.label,
                  })),
                ]}
              />
            </div>
            <div className="connector-field">
              <span>VIP</span>
              <AppSelect
                label="VIP"
                value={vip}
                onChange={setVip}
                options={[
                  { value: "", label: "Not mapped" },
                  ...(properties.data?.properties ?? []).map((p) => ({
                    value: p.name,
                    label: p.label,
                  })),
                ]}
              />
            </div>
            <Input
              aria-label="VIP plans"
              placeholder="VIP plans, comma separated"
              value={vipPlans}
              onChange={(e) => setVipPlans(e.target.value)}
            />
            <Input
              aria-label="Closed won threshold"
              placeholder="Closed-won threshold"
              value={threshold}
              onChange={(e) => setThreshold(e.target.value)}
            />
            <Button
              variant="outline"
              onClick={() => {
                void saveMapping();
              }}
            >
              Save mapping
            </Button>
          </div>
        )}
        {pending.data?.writebacks.map((item) => (
          <div
            key={`${item.ticket_id}:${item.connector_id}`}
            role="alert"
            className="space-y-2 rounded-md border p-3 text-sm"
          >
            <p>
              CRM note for ticket {item.ticket_id}: {item.status}. Check HubSpot
              before another attempt.
            </p>
            {(item.status === "uncertain" ||
              item.status === "dead_letter" ||
              item.status === "claimed") && (
              <>
                <Input
                  aria-label="HubSpot note ID"
                  placeholder="Existing HubSpot note ID"
                  value={noteIds[item.ticket_id] || ""}
                  onChange={(e) =>
                    setNoteIds({ ...noteIds, [item.ticket_id]: e.target.value })
                  }
                />
                <Button
                  size="sm"
                  variant="outline"
                  disabled={!noteIds[item.ticket_id]}
                  onClick={() => {
                    void apiClient
                      .reconcileCrmWriteback(
                        item.ticket_id,
                        item.connector_id,
                        "present",
                        noteIds[item.ticket_id],
                      )
                      .then(
                        () => {
                          void pending.refetch();
                        },
                        () => setError("Could not record reconciliation."),
                      );
                  }}
                >
                  I found this note
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    void apiClient
                      .reconcileCrmWriteback(
                        item.ticket_id,
                        item.connector_id,
                        "absent",
                      )
                      .then(
                        () => {
                          void pending.refetch();
                        },
                        () => setError("Could not requeue the note."),
                      );
                  }}
                >
                  I checked; no note exists
                </Button>
              </>
            )}
          </div>
        ))}
        {pending.data?.dead_letters.map((item) => (
          <div key={item.id} role="alert" className="space-y-2 text-sm">
            <p>CRM note needs attention: {item.last_error}</p>
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                void apiClient.retryCrmDeadLetter(item.id).then(
                  () => {
                    void pending.refetch();
                  },
                  () =>
                    setError("Reconcile this note in HubSpot before retrying."),
                );
              }}
            >
              Retry an unattempted note
            </Button>
          </div>
        ))}
        {error && <p role="alert">{error}</p>}
      </CardContent>
    </Card>
  );
}
