// Configure customer data sources and inspect their health.
"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PageHeader } from "@/components/dashboard/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { apiClient, type ConnectorInfo, type ConnectorSettings } from "@/lib/api/client";

const restExample = JSON.stringify({ base_url: "https://api.example.com", auth: { type: "bearer" }, endpoint: { method: "GET", path: "/orders?email={{customer.email}}" }, mapping: { status: { path: "$.status", type: "string" } } }, null, 2);
const sqlExample = JSON.stringify({ dialect: "postgres", host: "db.example.com", port: 5432, database: "orders", allowed_tables: [{ schema: "public", table: "orders" }], query: "SELECT orders.status FROM public.orders WHERE orders.email = :email", field_types: { status: "string" }, row_limit: 100 }, null, 2);

export default function ConnectorsPage() {
  const cache = useQueryClient();
  const data = useQuery({ queryKey: ["connectors"], queryFn: apiClient.listConnectors });
  const [id, setId] = useState("");
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"rest" | "sql">("rest");
  const [configuration, setConfiguration] = useState(restExample);
  const [fieldNames, setFieldNames] = useState("status");
  const [allowed, setAllowed] = useState<string[]>([]);
  const [enabled, setEnabled] = useState(false);
  const [credentials, setCredentials] = useState("");
  const [ticket, setTicket] = useState("");
  const [sampleEmail, setSampleEmail] = useState("buyer@example.com");
  const [preview, setPreview] = useState("");
  const [tableChoice, setTableChoice] = useState("");
  const [suggestions, setSuggestions] = useState<{ column_name: string; data_type: string }[]>([]);
  const [error, setError] = useState("");
  const refresh = () => cache.invalidateQueries({ queryKey: ["connectors"] });
  const save = useMutation({
    mutationFn: async () => {
      const config = JSON.parse(configuration) as Record<string, unknown>;
      const settings: ConnectorSettings = { name, kind, config, allowed_fields: allowed, enabled };
      return id ? apiClient.updateConnector(id, settings) : apiClient.createConnector(settings);
    },
    onSuccess: (result) => { setId(result.id); setError(""); void refresh(); },
    onError: (err) => setError(err instanceof Error ? err.message : "Could not save connector"),
  });
  const saveSecret = async () => {
    try {
      await apiClient.saveConnectorCredentials(id, JSON.parse(credentials) as Record<string, string>);
      setCredentials(""); setError("");
    } catch { setError("Could not save credentials. Check the vault and credential format."); }
  };
  const test = async () => {
    try {
      const result = await apiClient.testConnector(id, ticket);
      setPreview(JSON.stringify(result, null, 2)); setError(""); void refresh();
    } catch { setError("Could not test this connector with that ticket."); }
  };
  const suggest = async () => {
    try {
      const [schema, table] = tableChoice.split(".");
      const result = await apiClient.suggestConnectorSchema(id, ticket, schema, table);
      const entry = result.connector_context[id] as { rows?: { column_name: string; data_type: string }[] } | undefined;
      setSuggestions(entry?.rows || []); setError(result.connector_holds.join(", "));
    } catch { setError("Could not inspect this table."); }
  };
  const confirmSuggestion = (column: { column_name: string; data_type: string }) => {
    try {
      const config = JSON.parse(configuration) as Record<string, unknown>;
      const types = (config.field_types || {}) as Record<string, string>;
      const type = /int/i.test(column.data_type) ? "integer" : /numeric|decimal|real|double|float/i.test(column.data_type) ? "number" : /bool/i.test(column.data_type) ? "boolean" : "string";
      config.field_types = { ...types, [column.column_name]: type };
      setConfiguration(JSON.stringify(config, null, 2));
      const field = `rows.${column.column_name}`;
      setFieldNames([...new Set([...fields, field])].join(", "));
    } catch { setError("Configuration JSON is invalid."); }
  };
  const edit = (item: ConnectorInfo) => {
    setId(item.id); setName(item.name); setKind(item.kind); setConfiguration(JSON.stringify(item.config, null, 2));
    setAllowed(item.allowed_fields); setFieldNames(item.allowed_fields.join(", ")); setEnabled(item.enabled); setCredentials(""); setPreview("");
  };
  const fields = fieldNames.split(",").map((field) => field.trim()).filter(Boolean);
  let tables: { schema: string; table: string }[] = [];
  let pathPreview = "";
  try {
    const parsed = JSON.parse(configuration) as { allowed_tables?: { schema: string; table: string }[]; endpoint?: { path?: string } };
    tables = Array.isArray(parsed.allowed_tables) ? parsed.allowed_tables : [];
    const encodedEmail = encodeURIComponent(sampleEmail).replace(/[.!'()*]/g, (char) => `%${char.charCodeAt(0).toString(16).toUpperCase()}`);
    pathPreview = (parsed.endpoint?.path || "").replace(/{{\s*customer\.email\s*}}/g, encodedEmail);
  } catch { /* The editor may contain incomplete JSON while typing. */ }
  return <div className="space-y-6">
    <PageHeader title="Data connectors" description="Connect customer data and choose which fields the agent may see." />
    <Card><CardHeader><CardTitle>Connector health</CardTitle></CardHeader><CardContent className="space-y-3">
      <p className="text-sm text-muted-foreground">Outbound IP: {data.data?.outbound_ip || "Not configured"}. Free hosting usually does not provide a fixed outbound IP.</p>
      {data.isPending && <p>Loading connectors...</p>}
      {data.isError && <p role="alert">Could not load connectors.</p>}
      {data.data?.connectors.length === 0 && <p>No connectors yet. Add one below.</p>}
      {data.data?.connectors.map((item) => <div key={item.id} className="space-y-2 rounded-md border p-3">
        <div className="flex flex-wrap items-center justify-between gap-2"><strong>{item.name}</strong><Button variant="outline" onClick={() => edit(item)}>Edit</Button></div>
        <p className="text-sm">{item.kind.toUpperCase()} · {item.healthy ? "Healthy" : "Needs attention"} · Circuit {item.circuit_state}</p>
        <p className="break-words text-sm text-muted-foreground">Success: {item.successes}/{item.calls} · p95: {item.p95_ms === null ? "No calls" : `${item.p95_ms.toFixed(1)} ms`} · Last call: {item.last_call || "Never"} · Last error: {item.last_error || "None"}</p>
      </div>)}
      <Button variant="outline" onClick={() => { void apiClient.rotateConnectorCredentials().then(() => setError(""), () => setError("Could not rotate credentials.")); }}>Rotate tenant credentials</Button>
    </CardContent></Card>
    <Card><CardHeader><CardTitle>{id ? "Edit connector" : "Add connector"}</CardTitle></CardHeader><CardContent className="space-y-3">
      <Input aria-label="Connector name" placeholder="Connector name" value={name} onChange={(event) => setName(event.target.value)} />
      <label className="block text-sm">Connector type <select className="ml-2 rounded-md border bg-background p-2" value={kind} onChange={(event) => { const next = event.target.value as "rest" | "sql"; setKind(next); setConfiguration(next === "rest" ? restExample : sqlExample); setFieldNames(next === "rest" ? "status" : "rows.status"); setAllowed([]); }}><option value="rest">REST</option><option value="sql">SQL</option></select></label>
      <label className="block text-sm">Configuration JSON<textarea className="mt-1 min-h-48 w-full rounded-md border bg-background p-3 font-mono text-sm" value={configuration} onChange={(event) => setConfiguration(event.target.value)} /></label>
      {kind === "rest" && <div className="space-y-2"><label className="block text-sm">Sample email for local preview<Input value={sampleEmail} onChange={(event) => setSampleEmail(event.target.value)} /></label><p className="break-all text-sm text-muted-foreground">Path preview: {pathPreview || "Enter an endpoint path"}</p></div>}
      <p className="text-sm text-muted-foreground">For SQL, use a read-only database user. List each allowed schema and table, then write a named parameter such as :email. The parser is an extra layer, not a replacement for database permissions.</p>
      <Input aria-label="Available fields" placeholder="Available fields, comma separated" value={fieldNames} onChange={(event) => setFieldNames(event.target.value)} />
      <fieldset className="space-y-2"><legend className="text-sm font-medium">Fields the agent may see</legend>{fields.map((field) => <label className="block text-sm" key={field}><input type="checkbox" checked={allowed.includes(field)} onChange={(event) => setAllowed(event.target.checked ? [...allowed, field] : allowed.filter((item) => item !== field))} /> {field}</label>)}</fieldset>
      <label className="block text-sm"><input type="checkbox" checked={enabled} onChange={(event) => setEnabled(event.target.checked)} /> Enable connector</label>
      <div className="flex flex-wrap gap-2"><Button disabled={!name || save.isPending} onClick={() => save.mutate()}>Save settings</Button><Button variant="outline" onClick={() => { setId(""); setName(""); setAllowed([]); setEnabled(false); }}>New connector</Button></div>
      {id && <><label className="block text-sm">Credentials JSON, write only<Input type="password" autoComplete="off" value={credentials} onChange={(event) => setCredentials(event.target.value)} /></label><Button variant="outline" disabled={!credentials} onClick={() => { void saveSecret(); }}>Save credentials</Button>
      <label className="block text-sm">Verified ticket ID<Input value={ticket} onChange={(event) => setTicket(event.target.value)} /></label><Button variant="outline" disabled={!ticket} onClick={() => { void test(); }}>Test connection</Button></>}
      {id && kind === "sql" && <div className="space-y-2"><label className="block text-sm">Allowed table <select className="ml-2 rounded-md border bg-background p-2" value={tableChoice} onChange={(event) => setTableChoice(event.target.value)}><option value="">Choose a table</option>{tables.map((table) => <option key={`${table.schema}.${table.table}`} value={`${table.schema}.${table.table}`}>{table.schema}.{table.table}</option>)}</select></label><Button variant="outline" disabled={!ticket || !tableChoice} onClick={() => { void suggest(); }}>Suggest fields</Button>{suggestions.map((column) => <div className="flex flex-wrap items-center gap-2 text-sm" key={column.column_name}><span>{column.column_name} ({column.data_type})</span><Button variant="outline" onClick={() => confirmSuggestion(column)}>Confirm field</Button></div>)}</div>}
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}{preview && <pre className="overflow-auto rounded-md bg-muted p-3 text-sm">{preview}</pre>}
    </CardContent></Card>
  </div>;
}
