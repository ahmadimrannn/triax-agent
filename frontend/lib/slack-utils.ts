export type SlackCardState = "not_connected" | "connected" | "needs_reauth" | "disconnected";

export interface SlackStatusLike {
  connected: boolean;
  status: string | null;
  team_name: string | null;
  team_id?: string | null;
  connected_at?: string | null;
  review_channel_id?: string | null;
  approver_slack_user_ids?: string[];
  health?: string | null;
}

export const SLACK_ERROR_MESSAGES: Record<string, string> = {
  denied: "Slack connection was cancelled.",
  invalid_state: "That Slack connection link is invalid or expired. Try connecting again.",
  exchange_failed: "Slack did not return a token. Try connecting again.",
  missing_scopes: "Slack did not grant all required permissions. Check the app's bot scopes and reconnect.",
  workspace_taken: "That Slack workspace is already connected to another tenant.",
};

export const SLACK_REVIEW_CHANNEL_BANNER =
  "Drafts will only appear here in the dashboard until you set a review channel.";
export const SLACK_RECONNECT_BANNER = "Reconnect Slack";

export const REVIEW_CHANNEL_RE = /^[CG][A-Z0-9]+$/;
export const SLACK_USER_ID_RE = /^[UW][A-Z0-9]+$/;

export function getSlackCardState(status: SlackStatusLike | null | undefined): SlackCardState {
  if (!status || !status.status) return "not_connected";
  if (status.status === "active" && status.connected) return "connected";
  if (status.status === "needs_reauth") return "needs_reauth";
  if (status.status === "disconnected") return "disconnected";
  return "not_connected";
}

export function slackLoadNotice(
  query: string,
): { kind: "success" | "error"; message: string } | null {
  const params = new URLSearchParams(query.startsWith("?") ? query.slice(1) : query);
  if (params.get("slack") === "connected") {
    return { kind: "success", message: "Slack connected." };
  }
  const errorCode = params.get("slack_error");
  if (errorCode) {
    return {
      kind: "error",
      message: SLACK_ERROR_MESSAGES[errorCode] ?? `Slack connection failed: ${errorCode}.`,
    };
  }
  return null;
}

export function shouldShowReviewChannelBanner(status: SlackStatusLike | null | undefined): boolean {
  return (
    getSlackCardState(status) === "connected" &&
    !((status?.review_channel_id ?? "").trim().length > 0)
  );
}

export function shouldShowReconnectBanner(status: SlackStatusLike | null | undefined): boolean {
  const state = getSlackCardState(status);
  return state === "needs_reauth" || state === "disconnected";
}

export function shouldShowHealthWarning(status: SlackStatusLike | null | undefined): boolean {
  if (getSlackCardState(status) !== "connected") return false;
  const health = (status?.health ?? "").trim();
  return Boolean(health && health !== "ok");
}

export function isValidReviewChannelId(value: string): boolean {
  return REVIEW_CHANNEL_RE.test(value.trim());
}

export function parseApproverIds(input: string): string[] {
  const seen = new Set<string>();
  const ids: string[] = [];
  for (const piece of input.split(/[\s,]+/)) {
    const value = piece.trim();
    if (!value || seen.has(value)) continue;
    seen.add(value);
    ids.push(value);
  }
  return ids;
}

export function invalidApproverIds(ids: string[]): string[] {
  return ids.filter((id) => !SLACK_USER_ID_RE.test(id));
}
