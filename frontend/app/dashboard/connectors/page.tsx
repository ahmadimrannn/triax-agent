// Configure customer data sources and inspect their health.
"use client";

import { useEffect, useState } from "react";
import { Cable, Database, Layers3, Settings2 } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PageHeader } from "@/components/dashboard/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { AppSelect } from "@/components/ui/app-select";
import {
  apiClient,
  type ConnectorInfo,
  type ConnectorSettings,
} from "@/lib/api/client";
import { CommerceConnectors } from "@/components/dashboard/commerce-connectors";

const restExample = JSON.stringify(
  {
    base_url: "https://api.example.com",
    auth: { type: "bearer" },
    endpoint: { method: "GET", path: "/orders?email={{customer.email}}" },
    mapping: { status: { path: "$.status", type: "string" } },
  },
  null,
  2,
);
const sqlExample = JSON.stringify(
  {
    dialect: "postgres",
    host: "db.example.com",
    port: 5432,
    database: "orders",
    allowed_tables: [{ schema: "public", table: "orders" }],
    query:
      "SELECT orders.status FROM public.orders WHERE orders.email = :email",
    field_types: { status: "string" },
    row_limit: 100,
  },
  null,
  2,
);

export default function ConnectorsPage() {
  const cache = useQueryClient();
  const data = useQuery({
    queryKey: ["connectors"],
    queryFn: apiClient.listConnectors,
  });
  const postApprovals = useQuery({
    queryKey: ["connector-post-approvals"],
    queryFn: apiClient.listConnectorPostApprovals,
  });
  const [section, setSection] = useState<
    "health" | "provider" | "configuration" | "fields"
  >("configuration");
  useEffect(() => {
    if (section === "fields")
      document.getElementById("connector-fields")?.scrollIntoView({
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
          ? "auto"
          : "smooth",
        block: "start",
      });
  }, [section]);
  const [id, setId] = useState("");
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"rest" | "sql">("rest");
  const [configuration, setConfiguration] = useState(restExample);
  const [fieldNames, setFieldNames] = useState("status");
  const [allowed, setAllowed] = useState<string[]>([]);
  const [enabled, setEnabled] = useState(false);
  const [credentials, setCredentials] = useState("");
  const [credentialInputs, setCredentialInputs] = useState<
    Record<string, string>
  >({});
  const [schemaName, setSchemaName] = useState("");
  const [tableName, setTableName] = useState("");
  const [mappingName, setMappingName] = useState("");
  const [mappingPath, setMappingPath] = useState("");
  const [mappingType, setMappingType] = useState("string");
  const [activeOperation, setActiveOperation] = useState("");
  const [newOperation, setNewOperation] = useState("");
  const [ticket, setTicket] = useState("");
  const [sampleEmail, setSampleEmail] = useState("buyer@example.com");
  const [preview, setPreview] = useState("");
  const [postPreview, setPostPreview] = useState<{
    approval_id: string;
    expires_at: string;
    method: string;
    url: string;
    body: unknown;
    warning: string;
  } | null>(null);
  const [postPending, setPostPending] = useState(false);
  const [lastApprovalId, setLastApprovalId] = useState("");
  const [bodyInvalid, setBodyInvalid] = useState(false);
  const [tableChoice, setTableChoice] = useState("");
  const [suggestions, setSuggestions] = useState<
    { column_name: string; data_type: string }[]
  >([]);
  const [error, setError] = useState("");
  const refresh = () =>
    Promise.all([
      cache.invalidateQueries({ queryKey: ["connectors"] }),
      cache.invalidateQueries({ queryKey: ["connector-post-approvals"] }),
    ]);
  const save = useMutation({
    mutationFn: async () => {
      const config = JSON.parse(configuration) as Record<string, unknown>;
      const settings: ConnectorSettings = {
        name,
        kind,
        config,
        allowed_fields: allowed,
        enabled,
      };
      return id
        ? apiClient.updateConnector(id, settings)
        : apiClient.createConnector(settings);
    },
    onSuccess: (result) => {
      setId(result.id);
      setError("");
      void refresh();
    },
    onError: (err) =>
      setError(err instanceof Error ? err.message : "Could not save connector"),
  });
  const saveSecret = async () => {
    try {
      const values = credentials
        ? (JSON.parse(credentials) as Record<string, string>)
        : credentialInputs;
      await apiClient.saveConnectorCredentials(id, values);
      setCredentials("");
      setCredentialInputs({});
      setError("");
    } catch {
      setError(
        "Could not save credentials. Check the vault and credential format.",
      );
    }
  };
  const test = async () => {
    try {
      const result = await apiClient.testConnector(id, ticket);
      setPreview(JSON.stringify(result, null, 2));
      setError("");
      void refresh();
    } catch {
      setError("Could not test this connector with that ticket.");
    }
  };
  const preparePost = async () => {
    try {
      setPostPending(true);
      setPostPreview(
        await apiClient.previewConnectorPost(id, ticket, activeOperation),
      );
      setError("");
      void refresh();
    } catch {
      setError(
        "Could not prepare this POST. Check the verified ticket and saved settings.",
      );
    } finally {
      setPostPending(false);
    }
  };
  const approvePost = async () => {
    if (!postPreview) return;
    const approvalId = postPreview.approval_id;
    setLastApprovalId(approvalId);
    setPostPreview(null);
    try {
      setPostPending(true);
      const result = await apiClient.approveConnectorPost(approvalId);
      setPreview(JSON.stringify(result, null, 2));
      setError("");
      void refresh();
    } catch {
      setError(
        "The POST outcome may be uncertain. Check the external system before attempting another request.",
      );
    } finally {
      setPostPending(false);
    }
  };
  const suggest = async () => {
    try {
      const [schema, table] = tableChoice.split(".");
      const result = await apiClient.suggestConnectorSchema(
        id,
        ticket,
        schema,
        table,
      );
      const entry = result.connector_context[id] as
        { rows?: { column_name: string; data_type: string }[] } | undefined;
      setSuggestions(entry?.rows || []);
      setError(result.connector_holds.join(", "));
    } catch {
      setError("Could not inspect this table.");
    }
  };
  const confirmSuggestion = (column: {
    column_name: string;
    data_type: string;
  }) => {
    try {
      const type = /int/i.test(column.data_type)
        ? "integer"
        : /numeric|decimal|real|double|float/i.test(column.data_type)
          ? "number"
          : /bool/i.test(column.data_type)
            ? "boolean"
            : "string";
      updateConfig((value) => {
        value.field_types = {
          ...((value.field_types || {}) as object),
          [column.column_name]: type,
        };
      });
      const field = `${activeOperation ? `${activeOperation}.` : ""}rows.${column.column_name}`;
      setFieldNames([...new Set([...fields, field])].join(", "));
    } catch {
      setError("Configuration JSON is invalid.");
    }
  };
  const edit = (item: ConnectorInfo) => {
    if (item.kind !== "rest" && item.kind !== "sql") return;
    setId(item.id);
    setName(item.name);
    setKind(item.kind);
    setConfiguration(JSON.stringify(item.config, null, 2));
    const named = (item.config[
      item.kind === "rest" ? "endpoints" : "queries"
    ] || {}) as Record<string, Record<string, unknown>>;
    const available = Object.keys(named).length
      ? Object.entries(named).flatMap(([name, operation]) =>
          Object.keys(
            (operation[item.kind === "rest" ? "mapping" : "field_types"] ||
              {}) as object,
          ).map(
            (field) => `${name}.${item.kind === "sql" ? "rows." : ""}${field}`,
          ),
        )
      : item.kind === "rest"
        ? Object.keys((item.config.mapping || {}) as object)
        : Object.keys((item.config.field_types || {}) as object).map(
            (field) => `rows.${field}`,
          );
    setActiveOperation(Object.keys(named)[0] || "");
    setAllowed(item.allowed_fields);
    setFieldNames(
      [...new Set([...available, ...item.allowed_fields])].join(", "),
    );
    setEnabled(item.enabled);
    setCredentials("");
    setCredentialInputs({});
    setPreview("");
    setPostPreview(null);
  };
  const updateConfig = (update: (config: Record<string, unknown>) => void) => {
    try {
      const config = JSON.parse(configuration) as Record<string, unknown>;
      const groupKey = kind === "rest" ? "endpoints" : "queries";
      const group = config[groupKey] as
        Record<string, Record<string, unknown>> | undefined;
      if (activeOperation && group?.[activeOperation]) {
        const selected = group[activeOperation];
        const draft = { ...config };
        delete draft[groupKey];
        if (kind === "rest") {
          const { mapping, ...endpoint } = selected;
          draft.endpoint = endpoint;
          draft.mapping = mapping;
        } else {
          draft.query = selected.query;
          draft.field_types = selected.field_types;
        }
        update(draft);
        const operation =
          kind === "rest"
            ? { ...((draft.endpoint || {}) as object), mapping: draft.mapping }
            : { query: draft.query, field_types: draft.field_types };
        if (kind === "rest") {
          delete draft.endpoint;
          delete draft.mapping;
        } else {
          delete draft.query;
          delete draft.field_types;
        }
        draft[groupKey] = { ...group, [activeOperation]: operation };
        setConfiguration(JSON.stringify(draft, null, 2));
      } else {
        update(config);
        setConfiguration(JSON.stringify(config, null, 2));
      }
    } catch {
      setError("Fix the configuration JSON before using the form.");
    }
  };
  const addOperation = () => {
    if (!/^[A-Za-z_][A-Za-z0-9_]{0,63}$/.test(newOperation)) {
      setError("Use letters, numbers, or underscores for the operation name.");
      return;
    }
    try {
      const root = JSON.parse(configuration) as Record<string, unknown>;
      const groupKey = kind === "rest" ? "endpoints" : "queries";
      const existing = (root[groupKey] || {}) as Record<
        string,
        Record<string, unknown>
      >;
      if (existing[newOperation]) {
        setError("That operation already exists.");
        return;
      }
      let source: Record<string, unknown>;
      if (Object.keys(existing).length)
        source = existing[activeOperation] || Object.values(existing)[0];
      else if (kind === "rest") {
        source = {
          ...((root.endpoint || {}) as object),
          mapping: root.mapping,
        };
        delete root.endpoint;
        delete root.mapping;
      } else {
        source = { query: root.query, field_types: root.field_types };
        delete root.query;
        delete root.field_types;
      }
      const first = Object.keys(existing).length
        ? existing
        : { default: source };
      if (newOperation === "default" && !Object.keys(existing).length) {
        setError("Choose a name other than default.");
        return;
      }
      root[groupKey] = { ...first, [newOperation]: structuredClone(source) };
      const newFields = Object.keys(
        (source[kind === "rest" ? "mapping" : "field_types"] || {}) as object,
      ).map(
        (field) => `${newOperation}.${kind === "sql" ? "rows." : ""}${field}`,
      );
      if (!Object.keys(existing).length) {
        setAllowed(allowed.map((field) => `default.${field}`));
        setFieldNames(
          [...fields.map((field) => `default.${field}`), ...newFields].join(
            ", ",
          ),
        );
      } else setFieldNames([...new Set([...fields, ...newFields])].join(", "));
      setConfiguration(JSON.stringify(root, null, 2));
      setActiveOperation(newOperation);
      setNewOperation("");
      setError("");
    } catch {
      setError("Fix the configuration JSON before adding an operation.");
    }
  };
  const fields = fieldNames
    .split(",")
    .map((field) => field.trim())
    .filter(Boolean);
  let tables: { schema: string; table: string }[] = [];
  let pathPreview = "";
  let config: Record<string, unknown> = {};
  let operations: Record<string, Record<string, unknown>> = {};
  try {
    const parsed = JSON.parse(configuration) as {
      allowed_tables?: { schema: string; table: string }[];
      endpoint?: { path?: string };
    };
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed))
      throw new Error("Invalid configuration");
    config = parsed as Record<string, unknown>;
    operations = (config[kind === "rest" ? "endpoints" : "queries"] ||
      {}) as Record<string, Record<string, unknown>>;
    if (activeOperation && operations[activeOperation]) {
      const selected = operations[activeOperation];
      if (kind === "rest") {
        const { mapping, ...endpoint } = selected;
        config = { ...config, endpoint, mapping };
      } else
        config = {
          ...config,
          query: selected.query,
          field_types: selected.field_types,
        };
    }
    tables = Array.isArray(parsed.allowed_tables) ? parsed.allowed_tables : [];
    const encodedEmail = encodeURIComponent(sampleEmail).replace(
      /[.!'()*]/g,
      (char) => `%${char.charCodeAt(0).toString(16).toUpperCase()}`,
    );
    pathPreview = String(
      (config.endpoint as { path?: string } | undefined)?.path || "",
    ).replace(/{{\s*customer\.email\s*}}/g, encodedEmail);
  } catch {
    /* The editor may contain incomplete JSON while typing. */
  }
  const auth = (config.auth || {}) as Record<string, string>;
  const endpoint = (config.endpoint || {}) as Record<string, string>;
  const endpointMethod = String(endpoint.method || "GET").toUpperCase();
  const credentialKeys =
    kind === "sql"
      ? ["username", "password"]
      : auth.type === "bearer"
        ? ["token"]
        : auth.type === "api_key"
          ? ["api_key"]
          : auth.type === "basic"
            ? ["username", "password"]
            : auth.type === "oauth_client_credentials"
              ? ["client_id", "client_secret"]
              : [];
  return (
    <div className="space-y-6">
      <PageHeader
        title="Data connectors"
        description="Connect customer data and choose which fields the agent may see."
      />
      <div className="connection-layout">
        <nav
          className="dashboard-section-nav connection-sidebar"
          aria-label="Connector sections"
        >
          <button
            type="button"
            aria-current={section === "configuration" ? "page" : undefined}
            onClick={() => setSection("configuration")}
          >
            <Settings2 aria-hidden="true" />
            Configuration
          </button>
          <button
            type="button"
            aria-current={section === "health" ? "page" : undefined}
            onClick={() => setSection("health")}
          >
            <Cable aria-hidden="true" />
            Connections
          </button>
          <button
            type="button"
            aria-current={section === "provider" ? "page" : undefined}
            onClick={() => setSection("provider")}
          >
            <Database aria-hidden="true" />
            Commerce and CRM
          </button>
          <button
            type="button"
            aria-current={section === "fields" ? "page" : undefined}
            onClick={() => setSection("fields")}
          >
            <Layers3 aria-hidden="true" />
            Fields and access
          </button>
        </nav>
        <div className="connection-main space-y-6">
          <Card id="connector-health" hidden={section !== "health"}>
            <CardHeader>
              <CardTitle>Connector health</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <p className="text-sm text-muted-foreground">
                Outbound IP: {data.data?.outbound_ip || "Not configured"}. Free
                hosting usually does not provide a fixed outbound IP.
              </p>
              {data.isPending && <p>Loading connectors...</p>}
              {data.isError && (
                <p role="alert">
                  Could not load connectors.{" "}
                  <Button variant="ghost" onClick={() => data.refetch()}>
                    Try again
                  </Button>
                </p>
              )}
              {data.data?.connectors.length === 0 && (
                <p>No connectors yet. Add one below.</p>
              )}
              {data.data?.connectors
                .filter((item) => item.kind === "rest" || item.kind === "sql")
                .map((item) => (
                  <div key={item.id} className="space-y-2 border-b py-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <strong>{item.name}</strong>
                      <Button variant="outline" onClick={() => edit(item)}>
                        Edit
                      </Button>
                    </div>
                    <p className="text-sm">
                      {item.kind.toUpperCase()} ·{" "}
                      {item.healthy ? "Healthy" : "Needs attention"} · Circuit{" "}
                      {item.circuit_state}
                    </p>
                    <p className="break-words text-sm text-muted-foreground">
                      Success: {item.successes}/{item.calls} · p95:{" "}
                      {item.p95_ms === null
                        ? "No calls"
                        : `${item.p95_ms.toFixed(1)} ms`}{" "}
                      · Last call: {item.last_call || "Never"} · Last error:{" "}
                      {item.last_error || "None"}
                    </p>
                  </div>
                ))}
              <Button
                variant="outline"
                onClick={() => {
                  void apiClient.rotateConnectorCredentials().then(
                    () => setError(""),
                    () => setError("Could not rotate credentials."),
                  );
                }}
              >
                Rotate tenant credentials
              </Button>
              {postApprovals.isError && (
                <p role="alert" className="text-sm text-destructive">
                  Could not load POST approval history.
                </p>
              )}
              {(postApprovals.data?.approvals || [])
                .filter(
                  (item) =>
                    item.status === "claimed" || item.status === "uncertain",
                )
                .map((item) => (
                  <div className="rounded-md border p-3 text-sm" key={item.id}>
                    POST {item.operation || "default"} for ticket{" "}
                    {item.ticket_id}: {item.status}. Check the external system
                    before another attempt.
                  </div>
                ))}
            </CardContent>
          </Card>
          <div hidden={section !== "provider"}>
            <CommerceConnectors
              connectors={data.data?.connectors || []}
              refresh={() => {
                void refresh();
              }}
            />
          </div>
          <Card
            id="connector-configuration"
            className="connector-editor"
            hidden={section !== "configuration" && section !== "fields"}
          >
            <CardHeader>
              <CardTitle>{id ? "Edit connector" : "Add connector"}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-5">
              <div className="connector-section-heading">
                <h2>Connection details</h2>
                <p>Choose a name and the type of data source.</p>
              </div>
              <label className="connector-field">
                Connector name
                <Input
                  placeholder="For example, Orders API"
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                />
              </label>
              <div className="connector-field">
                <span>Connector type</span>
                <AppSelect
                  label="Connector type"
                  value={kind}
                  onChange={(value) => {
                    const next = value as "rest" | "sql";
                    setKind(next);
                    setActiveOperation("");
                    setConfiguration(
                      next === "rest" ? restExample : sqlExample,
                    );
                    setFieldNames(next === "rest" ? "status" : "rows.status");
                    setAllowed([]);
                    setBodyInvalid(false);
                  }}
                  options={[
                    { value: "rest", label: "REST" },
                    { value: "sql", label: "SQL" },
                  ]}
                />
              </div>
              {Object.keys(operations).length > 0 && (
                <div className="connector-field">
                  <span>Current operation</span>
                  <AppSelect
                    label="Current operation"
                    value={activeOperation}
                    onChange={(value) => {
                      setActiveOperation(value);
                      setBodyInvalid(false);
                    }}
                    options={Object.keys(operations).map((value) => ({
                      value,
                      label: value,
                    }))}
                  />
                </div>
              )}
              <div className="flex flex-wrap gap-2">
                <Input
                  aria-label="New operation name"
                  placeholder="New endpoint or query name"
                  value={newOperation}
                  onChange={(event) => setNewOperation(event.target.value)}
                />
                <Button
                  variant="outline"
                  disabled={!newOperation}
                  onClick={addOperation}
                >
                  Add named operation
                </Button>
              </div>
              <div className="connector-section-heading">
                <h2>Request configuration</h2>
                <p>Describe where Triax should look for customer data.</p>
              </div>
              {kind === "rest" ? (
                <div className="space-y-3">
                  <label className="block text-sm">
                    Base URL
                    <Input
                      value={String(config.base_url || "")}
                      onChange={(event) =>
                        updateConfig((value) => {
                          value.base_url = event.target.value;
                        })
                      }
                    />
                  </label>
                  <div className="connector-field">
                    <span>Method</span>
                    <AppSelect
                      label="Method"
                      value={endpointMethod}
                      onChange={(method) => {
                        updateConfig((value) => {
                          value.endpoint = { ...endpoint, method };
                        });
                        setBodyInvalid(false);
                      }}
                      options={[
                        { value: "GET", label: "GET" },
                        { value: "POST", label: "POST, requires approval" },
                      ]}
                    />
                  </div>
                  {endpointMethod === "POST" && (
                    <p className="text-sm text-muted-foreground">
                      POST can change the external system. It is held until an
                      admin reviews and approves one attempt. Use credentials
                      with the least access needed.
                    </p>
                  )}
                  <label className="block text-sm">
                    Endpoint path
                    <Input
                      value={endpoint.path || ""}
                      onChange={(event) =>
                        updateConfig((value) => {
                          value.endpoint = {
                            ...endpoint,
                            path: event.target.value,
                          };
                        })
                      }
                    />
                  </label>
                  {endpointMethod === "POST" && (
                    <label className="block text-sm">
                      JSON body template
                      <textarea
                        key={`${id}:${activeOperation}`}
                        className="mt-1 min-h-24 w-full rounded-md border bg-background p-3 font-mono text-sm"
                        defaultValue={JSON.stringify(
                          endpoint.body || {},
                          null,
                          2,
                        )}
                        onBlur={(event) => {
                          try {
                            const body = JSON.parse(event.target.value);
                            updateConfig((value) => {
                              value.endpoint = { ...endpoint, body };
                            });
                            setBodyInvalid(false);
                            setError("");
                          } catch {
                            setBodyInvalid(true);
                            setError("Enter a valid JSON body before saving.");
                          }
                        }}
                      />
                    </label>
                  )}
                  <div className="connector-field">
                    <span>Authentication</span>
                    <AppSelect
                      label="Authentication"
                      value={auth.type || "none"}
                      onChange={(type) =>
                        updateConfig((value) => {
                          value.auth = { type };
                        })
                      }
                      options={[
                        { value: "none", label: "None" },
                        { value: "bearer", label: "Bearer token" },
                        { value: "api_key", label: "API key header" },
                        { value: "basic", label: "Basic" },
                        {
                          value: "oauth_client_credentials",
                          label: "OAuth client credentials",
                        },
                      ]}
                    />
                  </div>
                  {auth.type === "api_key" && (
                    <label className="block text-sm">
                      API key header
                      <Input
                        value={auth.header || ""}
                        onChange={(event) =>
                          updateConfig((value) => {
                            value.auth = {
                              ...auth,
                              header: event.target.value,
                            };
                          })
                        }
                      />
                    </label>
                  )}
                  {auth.type === "oauth_client_credentials" && (
                    <label className="block text-sm">
                      Token URL
                      <Input
                        value={auth.token_url || ""}
                        onChange={(event) =>
                          updateConfig((value) => {
                            value.auth = {
                              ...auth,
                              token_url: event.target.value,
                            };
                          })
                        }
                      />
                    </label>
                  )}
                  <fieldset className="space-y-2">
                    <legend className="text-sm font-medium">
                      Add response field mapping
                    </legend>
                    <Input
                      aria-label="Field name"
                      placeholder="Field name"
                      value={mappingName}
                      onChange={(event) => setMappingName(event.target.value)}
                    />
                    <Input
                      aria-label="JSON path"
                      placeholder="JSON path, for example $.status"
                      value={mappingPath}
                      onChange={(event) => setMappingPath(event.target.value)}
                    />
                    <AppSelect
                      label="Field type"
                      value={mappingType}
                      onChange={setMappingType}
                      options={["string", "integer", "number", "boolean"].map(
                        (value) => ({ value, label: value }),
                      )}
                    />
                    <Button
                      variant="outline"
                      disabled={!mappingName || !mappingPath}
                      onClick={() => {
                        updateConfig((value) => {
                          value.mapping = {
                            ...((value.mapping || {}) as object),
                            [mappingName]: {
                              path: mappingPath,
                              type: mappingType,
                            },
                          };
                        });
                        const field = `${activeOperation ? `${activeOperation}.` : ""}${mappingName}`;
                        setFieldNames(
                          [...new Set([...fields, field])].join(", "),
                        );
                        setMappingName("");
                        setMappingPath("");
                      }}
                    >
                      Add field
                    </Button>
                  </fieldset>
                </div>
              ) : (
                <div className="space-y-3">
                  <div className="connector-field">
                    <span>Database type</span>
                    <AppSelect
                      label="Database type"
                      value={String(config.dialect || "postgres")}
                      onChange={(dialect) =>
                        updateConfig((value) => {
                          value.dialect = dialect;
                          value.port = dialect === "mysql" ? 3306 : 5432;
                        })
                      }
                      options={[
                        { value: "postgres", label: "Postgres" },
                        { value: "mysql", label: "MySQL" },
                      ]}
                    />
                  </div>
                  {["host", "port", "database"].map((key) => (
                    <label className="block text-sm" key={key}>
                      {key === "host"
                        ? "Database host"
                        : key === "port"
                          ? "Port"
                          : "Database name"}
                      <Input
                        value={String(config[key] || "")}
                        onChange={(event) =>
                          updateConfig((value) => {
                            value[key] =
                              key === "port"
                                ? Number(event.target.value)
                                : event.target.value;
                          })
                        }
                      />
                    </label>
                  ))}
                  <fieldset className="space-y-2">
                    <legend className="text-sm font-medium">
                      Allowed tables or views
                    </legend>
                    {tables.map((table) => (
                      <div
                        className="flex items-center gap-2 text-sm"
                        key={`${table.schema}.${table.table}`}
                      >
                        <span>
                          {table.schema}.{table.table}
                        </span>
                        <Button
                          variant="outline"
                          onClick={() =>
                            updateConfig((value) => {
                              value.allowed_tables = tables.filter(
                                (item) =>
                                  item.schema !== table.schema ||
                                  item.table !== table.table,
                              );
                            })
                          }
                        >
                          Remove
                        </Button>
                      </div>
                    ))}
                    <Input
                      aria-label="Schema name"
                      placeholder="Schema"
                      value={schemaName}
                      onChange={(event) => setSchemaName(event.target.value)}
                    />
                    <Input
                      aria-label="Table or view name"
                      placeholder="Table or view"
                      value={tableName}
                      onChange={(event) => setTableName(event.target.value)}
                    />
                    <Button
                      variant="outline"
                      disabled={!schemaName || !tableName}
                      onClick={() => {
                        updateConfig((value) => {
                          value.allowed_tables = [
                            ...tables,
                            { schema: schemaName, table: tableName },
                          ];
                        });
                        setSchemaName("");
                        setTableName("");
                      }}
                    >
                      Add allowed table
                    </Button>
                  </fieldset>
                  <label className="block text-sm">
                    Query template
                    <textarea
                      className="mt-1 min-h-24 w-full rounded-md border bg-background p-3 font-mono text-sm"
                      value={String(config.query || "")}
                      onChange={(event) =>
                        updateConfig((value) => {
                          value.query = event.target.value;
                        })
                      }
                    />
                  </label>
                  <label className="block text-sm">
                    Column that holds the customer email
                    <Input
                      value={String(
                        (
                          (config.identity_bindings || {}) as Record<
                            string,
                            string
                          >
                        ).email || "email",
                      )}
                      onChange={(event) =>
                        updateConfig((value) => {
                          value.identity_bindings = {
                            ...((value.identity_bindings || {}) as object),
                            email: event.target.value,
                          };
                        })
                      }
                    />
                  </label>
                </div>
              )}
              <details>
                <summary className="cursor-pointer text-sm">
                  Advanced configuration JSON
                </summary>
                <label className="block text-sm">
                  Configuration JSON
                  <textarea
                    className="mt-1 min-h-48 w-full rounded-md border bg-background p-3 font-mono text-sm"
                    value={configuration}
                    onChange={(event) => setConfiguration(event.target.value)}
                  />
                </label>
              </details>
              <label className="block text-sm">
                External ID system, if used
                <Input
                  placeholder="For example, shop"
                  value={String(config.identity_system || "")}
                  onChange={(event) =>
                    updateConfig((value) => {
                      value.identity_system = event.target.value;
                    })
                  }
                />
              </label>
              <label className="block text-sm">
                Maximum response bytes
                <Input
                  type="number"
                  min="1"
                  max="51200"
                  value={String(config.max_bytes || 51200)}
                  onChange={(event) =>
                    updateConfig((value) => {
                      value.max_bytes = Number(event.target.value);
                    })
                  }
                />
              </label>
              <label className="block text-sm">
                Cache seconds for reads
                <Input
                  type="number"
                  min="0"
                  max="300"
                  value={String(config.cache_seconds || 0)}
                  onChange={(event) =>
                    updateConfig((value) => {
                      value.cache_seconds = Number(event.target.value);
                    })
                  }
                />
              </label>
              {kind === "rest" && (
                <div className="space-y-2">
                  <label className="block text-sm">
                    Sample email for local preview
                    <Input
                      value={sampleEmail}
                      onChange={(event) => setSampleEmail(event.target.value)}
                    />
                  </label>
                  <p className="break-all text-sm text-muted-foreground">
                    Path preview: {pathPreview || "Enter an endpoint path"}
                  </p>
                </div>
              )}
              <p className="text-sm text-muted-foreground">
                For SQL, use a read-only database user. List each allowed schema
                and table, then write a named parameter such as :email. The
                parser is an extra layer, not a replacement for database
                permissions.
              </p>
              <div id="connector-fields" className="connector-section-heading">
                <h2>Fields and access</h2>
                <p>Choose the information the agent can use.</p>
              </div>
              <Input
                aria-label="Available fields"
                placeholder="Available fields, comma separated"
                value={fieldNames}
                onChange={(event) => setFieldNames(event.target.value)}
              />
              <fieldset className="space-y-2">
                <legend className="text-sm font-medium">
                  Fields the agent may see
                </legend>
                {fields.map((field) => (
                  <label className="block text-sm" key={field}>
                    <input
                      type="checkbox"
                      checked={allowed.includes(field)}
                      onChange={(event) =>
                        setAllowed(
                          event.target.checked
                            ? [...allowed, field]
                            : allowed.filter((item) => item !== field),
                        )
                      }
                    />{" "}
                    {field}
                  </label>
                ))}
              </fieldset>
              <label className="block text-sm">
                <input
                  type="checkbox"
                  checked={enabled}
                  onChange={(event) => setEnabled(event.target.checked)}
                />{" "}
                Enable connector
              </label>
              <div className="flex flex-wrap gap-2">
                <Button
                  disabled={!name || save.isPending || bodyInvalid}
                  onClick={() => save.mutate()}
                >
                  Save settings
                </Button>
                <Button
                  variant="outline"
                  onClick={() => {
                    setId("");
                    setName("");
                    setKind("rest");
                    setActiveOperation("");
                    setConfiguration(restExample);
                    setFieldNames("status");
                    setAllowed([]);
                    setEnabled(false);
                    setCredentials("");
                    setCredentialInputs({});
                    setPreview("");
                    setBodyInvalid(false);
                  }}
                >
                  New connector
                </Button>
              </div>
              {id && (
                <>
                  <div className="connector-section-heading">
                    <h2>Credentials and testing</h2>
                    <p>
                      Store credentials securely and test against a verified
                      ticket.
                    </p>
                  </div>
                  {credentialKeys.map((key) => (
                    <label className="block text-sm" key={key}>
                      {key.replaceAll("_", " ")}
                      <Input
                        type="password"
                        autoComplete="off"
                        value={credentialInputs[key] || ""}
                        onChange={(event) =>
                          setCredentialInputs({
                            ...credentialInputs,
                            [key]: event.target.value,
                          })
                        }
                      />
                    </label>
                  ))}
                  <details>
                    <summary className="cursor-pointer text-sm">
                      Advanced credentials JSON
                    </summary>
                    <label className="block text-sm">
                      Credentials JSON, write only
                      <Input
                        type="password"
                        autoComplete="off"
                        value={credentials}
                        onChange={(event) => setCredentials(event.target.value)}
                      />
                    </label>
                  </details>
                  <Button
                    variant="outline"
                    disabled={
                      !credentials &&
                      (!credentialKeys.length ||
                        !credentialKeys.every((key) => credentialInputs[key]))
                    }
                    onClick={() => {
                      void saveSecret();
                    }}
                  >
                    Save credentials
                  </Button>
                  <label className="block text-sm">
                    Verified ticket ID
                    <Input
                      value={ticket}
                      onChange={(event) => {
                        setTicket(event.target.value);
                        setPostPreview(null);
                      }}
                    />
                  </label>
                  <Button
                    variant="outline"
                    disabled={!ticket}
                    onClick={() => {
                      void test();
                    }}
                  >
                    Test connection
                  </Button>
                  {kind === "rest" && endpointMethod === "POST" && (
                    <Button
                      variant="outline"
                      disabled={!ticket || postPending}
                      onClick={() => {
                        void preparePost();
                      }}
                    >
                      Prepare POST for review
                    </Button>
                  )}
                </>
              )}
              {postPreview && (
                <div className="space-y-2 border-b py-4">
                  <p className="text-sm font-medium">{postPreview.warning}</p>
                  <p className="break-all text-sm">
                    {postPreview.method} {postPreview.url}
                  </p>
                  <pre className="overflow-auto rounded-md bg-muted p-2 text-sm">
                    {JSON.stringify(postPreview.body, null, 2)}
                  </pre>
                  <p className="text-sm">Expires: {postPreview.expires_at}</p>
                  <Button
                    disabled={postPending}
                    onClick={() => {
                      void approvePost();
                    }}
                  >
                    Approve one attempt
                  </Button>
                  <Button
                    variant="outline"
                    onClick={() => setPostPreview(null)}
                  >
                    Cancel
                  </Button>
                </div>
              )}
              {lastApprovalId && (
                <div className="space-y-2">
                  <Button
                    variant="outline"
                    onClick={() => {
                      void apiClient.connectorPostStatus(lastApprovalId).then(
                        (result) => {
                          setPreview(JSON.stringify(result, null, 2));
                          setError("");
                        },
                        () => setError("Could not load approval status."),
                      );
                    }}
                  >
                    Check last POST status
                  </Button>
                  <p className="text-sm text-muted-foreground">
                    If the status is claimed or uncertain, check the external
                    system before preparing another request.
                  </p>
                </div>
              )}
              {id && kind === "sql" && (
                <div className="space-y-2">
                  <div className="connector-field">
                    <span>Allowed table</span>
                    <AppSelect
                      label="Allowed table"
                      value={tableChoice}
                      onChange={setTableChoice}
                      options={[
                        { value: "", label: "Choose a table" },
                        ...tables.map((table) => ({
                          value: `${table.schema}.${table.table}`,
                          label: `${table.schema}.${table.table}`,
                        })),
                      ]}
                    />
                  </div>
                  <Button
                    variant="outline"
                    disabled={!ticket || !tableChoice}
                    onClick={() => {
                      void suggest();
                    }}
                  >
                    Suggest fields
                  </Button>
                  {suggestions.map((column) => (
                    <div
                      className="flex flex-wrap items-center gap-2 text-sm"
                      key={column.column_name}
                    >
                      <span>
                        {column.column_name} ({column.data_type})
                      </span>
                      <Button
                        variant="outline"
                        onClick={() => confirmSuggestion(column)}
                      >
                        Confirm field
                      </Button>
                    </div>
                  ))}
                </div>
              )}
              {error && (
                <p role="alert" className="text-sm text-destructive">
                  {error}
                </p>
              )}
              {preview && (
                <pre className="overflow-auto rounded-md bg-muted p-3 text-sm">
                  {preview}
                </pre>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
