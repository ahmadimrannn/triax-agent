export interface AdminProfile {
  id: string;
  email: string;
  name: string;
  role: string;
  tenant_id: string;
  tenant_name: string;
}

export interface RetrievedChunk {
  id: string;
  chunk_text: string;
  chunk_index?: number | null;
  document_title?: string | null;
  distance?: number | null;
}

export interface ReviewerNote {
  reason_code?: string;
  issue_summary?: string;
  best_distance?: number | null;
  retrieved_chunk_ids?: string[];
  suggested_action?: string;
  check_reason?: string;
  invalid_citations?: string[];
  [key: string]: unknown;
}

export interface ReviewIssueItem {
  issue_id: string;
  review_ref?: string | null;
  proposal_id: string;
  category: string;
  urgency: "low" | "medium" | "high" | "critical" | string;
  summary: string | null;
  intent?: string | null;
  smalltalk_kind?: string | null;
  draft_text: string | null;
  reviewer_note?: ReviewerNote | null;
  grounding_status: "grounded" | "partial" | "insufficient_evidence" | string | null;
  status: string;
  citations: string[];
  tool_citations?: string[];
  gate_passed?: boolean;
  uncovered_aspects: string[];
  retrieved_chunks: RetrievedChunk[];
  decision?: "approved" | "rejected" | null;
  edited_text?: string | null;
  reject_reason?: string | null;
  decided_by?: string | null;
  decided_at?: string | null;
}

export interface SlackSourceMeta {
  channel_id?: string | null;
  channel_name?: string | null;
  slack_user_id?: string | null;
  ts?: string | null;
}

export interface ReviewQueueTicket {
  ticket_id: string;
  ticket_body: string;
  ticket_source: string | null;
  connector_hold_reason?: string | null;
  gate_reasons?: string[];
  tool_facts?: { source_id: string; connector: string; fetched_at: string; fields: Record<string, unknown> }[];
  sender?: string | null;
  subject?: string | null;
  source_meta?: SlackSourceMeta | null;
  channel_name?: string | null;
  external_thread_id?: string | null;
  external_ticket_id?: string | null;
  created_at: string;
  threshold: number;
  sla_breached: boolean;
  decided_count: number;
  total_issues: number;
  issues: ReviewIssueItem[];
}

export interface ReviewPreviewResponse {
  ticket_id: string;
  final_message: string | null;
  ticket_status: string;
  decided_count: number;
  total_issues: number;
  all_decided: boolean;
}

export interface TicketSummary {
  id: string;
  body: string;
  category: string;
  urgency: "low" | "medium" | "high" | "critical" | string;
  status: string;
  source: string | null;
  sender?: string | null;
  subject?: string | null;
  last_error?: string | null;
  created_at: string;
}

export interface TicketIssueItem {
  category: string;
  urgency: string;
  summary: string;
  intent?: string | null;
  smalltalk_kind?: string | null;
}

export interface TicketProposalItem {
  proposal_id: string;
  issue_id: string;
  category: string;
  urgency: string;
  intent?: string | null;
  draft_text: string | null;
  reviewer_note?: ReviewerNote | null;
  citations: string[];
  grounding_status: string | null;
  uncovered_aspects: string[];
  status: string;
  decided_by: string | null;
  decided_at: string | null;
}

export interface OutboundLogItem {
  id: string;
  source: string;
  message_id: string;
  sent_at: string;
}

export interface TokenUsageItem {
  node_name: string;
  model: string;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  created_at: string;
}

export interface ConversationMessage {
  id: string;
  ticket_id: string;
  direction: "inbound" | "outbound";
  sender_role: "customer" | "staff" | "system";
  sender: string | null;
  subject: string | null;
  body: string | null;
  provider_message_id: string | null;
  provider_timestamp: string | null;
  recorded_at: string;
  admission: { disposition?: string; reasons?: string[] };
}

export interface ConversationPage {
  messages: ConversationMessage[];
  next_before: string | null;
}

export interface DeliveryEvidence {
  status: "found" | "no_match" | "ambiguous" | "inconclusive";
  lookup_id: string;
  provider_message_id: string | null;
  candidate_ids: string[];
}

export interface UnconfirmedDelivery {
  turn_id: string;
  claimed_at: string;
  retry_eligible: boolean;
}

export interface TicketDetailResponse {
  ticket: TicketSummary & {
    customer_id?: string | null;
    identity_level?: "verified" | "unverified";
    identity_reason?: string | null;
    connector_hold_reason?: string | null;
    order_snapshot?: { order_id: string; placed_at: string; totals: string; currency: string; payment_status: string; fulfilment_status: string; refund_status: string; items: { name: string; quantity: number | string; unit_price: string }[] | "unknown"; shipments: { tracking_number: string; carrier: string; status: string; estimated_arrival: string; tracking_age_seconds: number | string; tracking_stale: boolean; late: boolean | string }[] }[] | null;
    crm_context?: { status?: string; lifecycle?: string; plan?: string; vip_status?: string; vip_reasons?: string[]; company?: string; owner?: string; last_activity?: string; open_deals?: { name: string; amount: string; stage: string }[] } | null;
    external_id?: string | null;
    thread_ref?: string | null;
    thread_id?: string | null;
    turn_status?: string | null;
    pending_question?: string | null;
    previous_ticket_id?: string | null;
    intake_safety?: {
      disposition: string;
      reasons: string[];
      send_reasons?: string[];
      excerpt?: string;
      retry_at?: string;
      send_retry_at?: string;
      original_truncated?: boolean;
      handled_at?: string;
    } | null;
  };
  issues: TicketIssueItem[];
  proposals: TicketProposalItem[];
  outbound_log: OutboundLogItem[];
  token_usage: TokenUsageItem[];
  transcript?: ConversationPage;
  unconfirmed_deliveries?: UnconfirmedDelivery[];
}

export interface PlaygroundSubmitResponse {
  ticket_id: string;
  gate_decision: {
    route: "auto_send" | "human_review" | string;
    reasons: string[];
    ticket_score: number | null;
    threshold: number;
    draft_hash: string;
  } | null;
  issues: TicketIssueItem[];
}

export interface KnowledgeDocument {
  id: string;
  title: string;
  source: string;
  chunk_count: number;
  created_at?: string;
}

export interface EvalRunDetail {
  id: string;
  verdict: "correct" | "partial" | "wrong" | string;
  expected_route: string;
  actual_route: string;
  ticket_score: number | null;
}

export interface EvalRun {
  id: string;
  trigger_type: string;
  candidate_config: TenantConfig;
  baseline_correct: number;
  candidate_correct: number;
  candidate_partial: number;
  candidate_wrong: number;
  passed: boolean;
  created_at: string;
  details?: EvalRunDetail[];
}

export interface TenantConfig {
  category_autonomy: Record<string, "shadow" | "suggest" | "auto">;
  late_after_days: number;
  intent_connector_map: Record<string, string[]>;
  enabled_languages: string[];
  kb_language: string;
  auto_send_non_english: boolean;
  tone: string;
  formality: string;
  language_styles: Record<string, { greeting: string; greeting_no_name: string; sign_off: string; sign_off_no_name: string; required_lines: string[] }>;
  language_template_overrides: Record<string, Record<string, string>>;
  max_reply_words: number;
  banned_words: string[];
  emoji_allowed: boolean;
  style_samples: string[];
  vip_senders?: string[];
  escalation_keywords?: string[];
  auto_send_max_distance: number;
  never_auto_send_categories: string[];
  categories: string[];
  retrieval_top_k: number;
  retrieval_max_distance: number;
}

export interface ModelUsageRow {
  model: string;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
}

export interface UsageReport {
  tenant_id: string;
  start_date: string | null;
  end_date: string | null;
  ticket_volume: number;
  auto_sent_count: number;
  human_review_count: number;
  pending_review_count?: number;
  failed_count?: number;
  auto_send_rate_pct: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number;
  by_model: ModelUsageRow[];
}

export interface IntegrationInfo {
  id: string;
  provider: string;
  status: string;
  external_account_id: string | null;
  external_name: string | null;
  scopes: string[] | null;
  last_synced_at: string | null;
  last_error: string | null;
  updated_at: string | null;
}

export interface SlackStatus {
  email_scope_reconnect_required: boolean;
  connected: boolean;
  status: string | null;
  team_name: string | null;
  team_id: string | null;
  connected_at: string | null;
  review_channel_id: string | null;
  approver_slack_user_ids: string[];
  health: string | null;
}

export interface SlackSettingsUpdate {
  ok: boolean;
  review_channel_id: string | null;
  approver_slack_user_ids: string[];
}

export interface SlackTestResponse {
  ok: boolean;
  error?: string;
}

export interface TeamMember {
  id: string;
  email: string;
  name: string;
  role: string;
  created_at: string;
}
