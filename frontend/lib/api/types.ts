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
  document_title?: string | null;
}

export interface ReviewQueueItem {
  proposal_id: string;
  ticket_id: string;
  issue_id: string;
  category: string;
  urgency: "low" | "medium" | "high" | "critical" | string;
  draft_text: string | null;
  citations: string[];
  grounding_status: "grounded" | "partial" | "insufficient_evidence" | string | null;
  uncovered_aspects: string[];
  status: string;
  created_at: string;
  ticket_body: string;
  ticket_source: string | null;
  issue_summary: string | null;
  retrieved_chunks: RetrievedChunk[];
}

export interface TicketSummary {
  id: string;
  body: string;
  category: string;
  urgency: "low" | "medium" | "high" | "critical" | string;
  status: string;
  source: string | null;
  created_at: string;
}

export interface TicketIssueItem {
  category: string;
  urgency: string;
  summary: string;
}

export interface TicketProposalItem {
  proposal_id: string;
  issue_id: string;
  category: string;
  urgency: string;
  draft_text: string | null;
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

export interface TicketDetailResponse {
  ticket: TicketSummary & {
    external_id?: string | null;
    thread_ref?: string | null;
    thread_id?: string | null;
  };
  issues: TicketIssueItem[];
  proposals: TicketProposalItem[];
  outbound_log: OutboundLogItem[];
  token_usage: TokenUsageItem[];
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

export interface TeamMember {
  id: string;
  email: string;
  name: string;
  role: string;
  created_at: string;
}
