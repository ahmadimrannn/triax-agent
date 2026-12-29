import type {
  AdminProfile,
  ConversationPage,
  DeliveryEvidence,
  EvalRun,
  IntegrationInfo,
  KnowledgeDocument,
  PlaygroundSubmitResponse,
  ReviewPreviewResponse,
  ReviewQueueTicket,
  SlackSettingsUpdate,
  SlackStatus,
  SlackTestResponse,
  TeamMember,
  TenantConfig,
  TicketDetailResponse,
  TicketSummary,
  UsageReport,
} from "./types";

export interface CustomerSummary {
  id: string;
  display_name: string;
  created_at: string;
  emails: string[];
}

export interface ConnectorSettings {
  name: string;
  kind: "rest" | "sql" | "shopify" | "stripe" | "hubspot" | "ship24";
  config: Record<string, unknown>;
  allowed_fields: string[];
  enabled: boolean;
}

export interface ConnectorInfo extends ConnectorSettings {
  id: string;
  calls: number;
  successes: number;
  p95_ms: number | null;
  last_call: string | null;
  last_error: string | null;
  circuit_state: string;
  healthy: boolean;
  health: "healthy" | "degraded" | "unhealthy";
  health_checked_at: string | null;
  has_full_history: boolean;
}

export interface CustomerDetail {
  customer: Omit<CustomerSummary, "emails">;
  identifiers: { type: string; system: string; value: string }[];
  tickets: { id: string; subject: string | null; status: string; identity_level: string; identity_reason: string | null; created_at: string }[];
}

export class ApiError extends Error {
  detail?: unknown;
  status?: number;

  constructor(message: string, status?: number, detail?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (!(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const resp = await fetch(`/api/backend${normalizedPath}`, {
    ...init,
    headers,
    credentials: "include",
  });

  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const detail = (data as { detail?: unknown })?.detail;
    const msg =
      typeof detail === "string"
        ? detail
        : typeof detail === "object" && detail !== null && "message" in detail
          ? String((detail as { message: unknown }).message)
          : `Request failed (${resp.status})`;
    throw new ApiError(msg, resp.status, detail);
  }
  return data as T;
}

export const apiClient = {
  me: () => apiFetch<AdminProfile>("/auth/me"),

  listConnectors: () => apiFetch<{ connectors: ConnectorInfo[]; outbound_ip: string | null }>("/dashboard/connectors"),
  startProviderConnect: (provider: "shopify" | "hubspot", id: string) => apiFetch<{ authorize_url: string }>(`/integrations/${provider}/connect/${encodeURIComponent(id)}`),
  hubspotProperties: (id: string) => apiFetch<{ properties: { name: string; label: string; type: string }[] }>(`/dashboard/connectors/${encodeURIComponent(id)}/hubspot-properties`),
  crmWritebacks: () => apiFetch<{ writebacks: { ticket_id: string; connector_id: string; status: string }[]; dead_letters: { id: string; last_error: string }[] }>("/dashboard/connectors/crm/writebacks"),
  reconcileCrmWriteback: (ticketId: string, connectorId: string, outcome: "present" | "absent", noteId?: string) => apiFetch<{ ok: boolean }>(`/dashboard/connectors/crm/writebacks/${encodeURIComponent(ticketId)}/${encodeURIComponent(connectorId)}/reconcile`, { method: "POST", body: JSON.stringify({ outcome, note_id: noteId }) }),
  retryCrmDeadLetter: (id: string) => apiFetch<{ ok: boolean }>(`/dashboard/connectors/crm/dead-letters/${encodeURIComponent(id)}/retry`, { method: "POST" }),
  createConnector: (settings: ConnectorSettings) => apiFetch<{ id: string }>("/dashboard/connectors", { method: "POST", body: JSON.stringify(settings) }),
  updateConnector: (id: string, settings: ConnectorSettings) => apiFetch<{ id: string }>(`/dashboard/connectors/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(settings) }),
  saveConnectorCredentials: (id: string, credentials: Record<string, string>) => apiFetch<{ ok: boolean }>(`/dashboard/connectors/${encodeURIComponent(id)}/credentials`, { method: "PUT", body: JSON.stringify({ credentials }) }),
  testConnector: (id: string, ticketId: string) => apiFetch<{ connector_context: Record<string, unknown>; connector_holds: string[] }>(`/dashboard/connectors/${encodeURIComponent(id)}/test/${encodeURIComponent(ticketId)}`, { method: "POST" }),
  previewConnectorPost: (id: string, ticketId: string, operation: string) => apiFetch<{ approval_id: string; expires_at: string; method: string; url: string; body: unknown; warning: string }>(`/dashboard/connectors/${encodeURIComponent(id)}/post-preview/${encodeURIComponent(ticketId)}?${new URLSearchParams({ operation })}`, { method: "POST" }),
  approveConnectorPost: (approvalId: string) => apiFetch<{ status: string; data: Record<string, unknown>; hold_reason: string | null }>(`/dashboard/connectors/post-approvals/${encodeURIComponent(approvalId)}/execute`, { method: "POST" }),
  connectorPostStatus: (approvalId: string) => apiFetch<{ id: string; status: string; claimed_at: string | null }>(`/dashboard/connectors/post-approvals/${encodeURIComponent(approvalId)}`),
  listConnectorPostApprovals: () => apiFetch<{ approvals: { id: string; connector_id: string; ticket_id: string; operation: string; status: string; claimed_at: string | null }[] }>("/dashboard/connectors/post-approvals"),
  suggestConnectorSchema: (id: string, ticketId: string, schema: string, table: string) => apiFetch<{ connector_context: Record<string, unknown>; connector_holds: string[] }>(`/dashboard/connectors/${encodeURIComponent(id)}/schema/${encodeURIComponent(ticketId)}?${new URLSearchParams({ schema, table })}`, { method: "POST" }),
  rotateConnectorCredentials: () => apiFetch<{ ok: boolean }>("/dashboard/connectors/rotate", { method: "POST" }),

  listCustomers: (query = "") => apiFetch<{ customers: CustomerSummary[] }>(`/dashboard/customers?q=${encodeURIComponent(query)}`),
  getCustomer: (id: string) => apiFetch<CustomerDetail>(`/dashboard/customers/${encodeURIComponent(id)}`),
  createCustomer: (payload: { display_name: string; type: string; value: string; system?: string }) =>
    apiFetch<{ id: string }>("/dashboard/customers", { method: "POST", body: JSON.stringify(payload) }),
  mergeCustomer: (id: string, target_id: string) => apiFetch<{ ok: boolean }>(`/dashboard/customers/${encodeURIComponent(id)}/merge`, {
    method: "POST", body: JSON.stringify({ target_id }),
  }),

  getReviewQueue: () => apiFetch<{ items: ReviewQueueTicket[] }>("/dashboard/review-queue"),

  getReviewPreview: (ticketId: string) =>
    apiFetch<ReviewPreviewResponse>(`/dashboard/review-queue/${ticketId}/preview`),

  decideReview: (
    ticketId: string,
    payload: {
      issue_id: string;
      action: "approve" | "reject";
      edited_text?: string;
      reject_reason?: string;
      review_ref?: string;
    }
  ) =>
    apiFetch<{
      ok: boolean;
      ticket_id: string;
      issue_id: string;
      status: string;
      all_decided: boolean;
      sent?: boolean;
      outbound_blocked?: string | null;
      decided_count: number;
      total_issues: number;
      resumed: boolean;
    }>(`/dashboard/review-queue/${ticketId}/decide`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listTickets: (limit = 100, status?: string) => {
    const q = new URLSearchParams({ limit: String(limit) });
    if (status) q.set("status", status);
    return apiFetch<{ tickets: TicketSummary[] }>(`/dashboard/tickets?${q.toString()}`);
  },

  getTicketDetail: (ticketId: string) =>
    apiFetch<TicketDetailResponse>(`/dashboard/tickets/${ticketId}`),

  getEarlierMessages: (ticketId: string, before: string) =>
    apiFetch<ConversationPage>(`/dashboard/tickets/${ticketId}/messages?before=${encodeURIComponent(before)}`),

  lookupDelivery: (ticketId: string, turnId: string) =>
    apiFetch<DeliveryEvidence>(`/dashboard/tickets/${ticketId}/turns/${turnId}/lookup-delivery`, { method: "POST" }),

  confirmDelivery: (ticketId: string, turnId: string, providerId: string) =>
    apiFetch<{ ok: boolean }>(`/dashboard/tickets/${ticketId}/turns/${turnId}/confirm-delivery`, {
      method: "POST", body: JSON.stringify({ provider_message_id: providerId }),
    }),

  retryDelivery: (ticketId: string, turnId: string, lookupId: string) =>
    apiFetch<{ sent: boolean; reason: string | null }>(`/dashboard/tickets/${ticketId}/turns/${turnId}/retry-delivery`, {
      method: "POST", body: JSON.stringify({ lookup_id: lookupId }),
    }),

  markTicketHandled: (ticketId: string) =>
    apiFetch<{ ok: boolean }>(`/dashboard/tickets/${ticketId}/mark-handled`, { method: "POST" }),

  submitTicket: (ticketText: string) =>
    apiFetch<PlaygroundSubmitResponse>("/dashboard/tickets", {
      method: "POST",
      body: JSON.stringify({ ticket_text: ticketText }),
    }),

  listDocuments: () => apiFetch<{ documents: KnowledgeDocument[] }>("/dashboard/documents"),

  uploadDocument: (title: string, file: File) => {
    const fd = new FormData();
    fd.append("title", title);
    fd.append("file", file);
    return apiFetch<{ document_id: string; chunks_created: number }>("/dashboard/documents", {
      method: "POST",
      body: fd,
    });
  },

  updateDocument: (docId: string, title: string, file: File) => {
    const fd = new FormData();
    fd.append("title", title);
    fd.append("file", file);
    return apiFetch<{ document_id: string; chunks_created: number; eval_run: EvalRun }>(
      `/dashboard/documents/${docId}`,
      { method: "PUT", body: fd }
    );
  },

  deleteDocument: (docId: string) =>
    apiFetch<{ deleted: boolean; document_id: string; eval_run: EvalRun }>(
      `/dashboard/documents/${docId}`,
      { method: "DELETE" }
    ),

  getConfig: () => apiFetch<TenantConfig>("/dashboard/config"),

  updateConfig: (cfg: TenantConfig, confirmation?: string) =>
    apiFetch<{ config: TenantConfig; eval_run: EvalRun }>("/dashboard/config", {
      method: "PUT",
      headers: confirmation ? { "X-Promotion-Confirmation": confirmation } : {},
      body: JSON.stringify(cfg),
    }),

  getShadowReport: () => apiFetch<{shadow_tickets: number; gate_passed: number; evaluated: number; wrong_send: number; approved: number; approved_unedited: number; unedited_approval_rate: number; ready_for_suggest: boolean; ready_for_auto: boolean}>("/dashboard/shadow-report"),

  getUsage: (startDate?: string, endDate?: string) => {
    const q = new URLSearchParams();
    if (startDate) q.set("start_date", startDate);
    if (endDate) q.set("end_date", endDate);
    const qs = q.toString();
    return apiFetch<UsageReport>(`/dashboard/usage${qs ? `?${qs}` : ""}`);
  },

  listEvals: () => apiFetch<{ eval_runs: EvalRun[] }>("/dashboard/evals"),

  listIntegrations: () =>
    apiFetch<{ integrations: IntegrationInfo[] }>("/dashboard/integrations"),

  slackStatus: () => apiFetch<SlackStatus>("/integrations/slack/status"),

  slackConnect: () =>
    apiFetch<{ authorize_url: string }>("/integrations/slack/connect"),

  slackDisconnect: () =>
    apiFetch<{ ok: boolean; status: string }>("/integrations/slack/disconnect", {
      method: "POST",
    }),

  slackUpdateSettings: (payload: {
    review_channel_id?: string | null;
    approver_slack_user_ids?: string[];
  }) =>
    apiFetch<SlackSettingsUpdate>("/integrations/slack/settings", {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  slackTestReviewChannel: () =>
    apiFetch<SlackTestResponse>("/integrations/slack/test-review-channel", {
      method: "POST",
    }),

  listTeam: () => apiFetch<{ members: TeamMember[] }>("/dashboard/team"),
};
