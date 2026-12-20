import assert from "node:assert/strict";
import test from "node:test";

import {
  SLACK_ERROR_MESSAGES,
  SLACK_RECONNECT_BANNER,
  SLACK_REVIEW_CHANNEL_BANNER,
  getSlackCardState,
  invalidApproverIds,
  isValidReviewChannelId,
  parseApproverIds,
  shouldShowHealthWarning,
  shouldShowReconnectBanner,
  shouldShowReviewChannelBanner,
  slackLoadNotice,
  type SlackStatusLike,
} from "./slack-utils.ts";

function status(overrides: Partial<SlackStatusLike> = {}): SlackStatusLike {
  return {
    connected: true,
    status: "active",
    team_name: "Acme Workspace",
    team_id: "T123",
    connected_at: "2026-12-19T10:00:00Z",
    review_channel_id: "C123456",
    approver_slack_user_ids: ["U123"],
    health: "ok",
    ...overrides,
  };
}

test("slack card states: not connected, connected, needs_reauth, disconnected", () => {
  assert.equal(getSlackCardState(null), "not_connected");
  assert.equal(getSlackCardState({ connected: false, status: null, team_name: null }), "not_connected");
  assert.equal(getSlackCardState(status()), "connected");
  assert.equal(getSlackCardState(status({ connected: false, status: "needs_reauth" })), "needs_reauth");
  assert.equal(getSlackCardState(status({ connected: false, status: "disconnected" })), "disconnected");
});

test("reconnect banner only for needs_reauth and disconnected", () => {
  assert.equal(SLACK_RECONNECT_BANNER, "Reconnect Slack");
  assert.equal(shouldShowReconnectBanner(status({ connected: false, status: "needs_reauth" })), true);
  assert.equal(shouldShowReconnectBanner(status({ connected: false, status: "disconnected" })), true);
  assert.equal(shouldShowReconnectBanner(status()), false);
  assert.equal(shouldShowReconnectBanner(null), false);
});

test("review channel banner when connected without a review channel", () => {
  assert.equal(
    SLACK_REVIEW_CHANNEL_BANNER,
    "Drafts will only appear here in the dashboard until you set a review channel.",
  );
  assert.equal(shouldShowReviewChannelBanner(status({ review_channel_id: null })), true);
  assert.equal(shouldShowReviewChannelBanner(status({ review_channel_id: "  " })), true);
  assert.equal(shouldShowReviewChannelBanner(status({ review_channel_id: "C123456" })), false);
  assert.equal(shouldShowReviewChannelBanner(status({ connected: false, status: "disconnected" })), false);
});

test("health warning shows only for active connected integrations with an error", () => {
  assert.equal(shouldShowHealthWarning(status({ health: "ok" })), false);
  assert.equal(shouldShowHealthWarning(status({ health: "Triax is not in that channel." })), true);
  assert.equal(shouldShowHealthWarning(status({ connected: false, status: "needs_reauth", health: "needs_reauth" })), false);
});

test("load notices for ?slack=connected and every error code", () => {
  assert.deepEqual(slackLoadNotice("?slack=connected"), {
    kind: "success",
    message: "Slack connected.",
  });
  for (const code of ["denied", "invalid_state", "exchange_failed", "missing_scopes", "workspace_taken"]) {
    assert.ok(SLACK_ERROR_MESSAGES[code], `missing message for ${code}`);
    const notice = slackLoadNotice(`?slack_error=${code}`);
    assert.equal(notice?.kind, "error");
    assert.equal(notice?.message, SLACK_ERROR_MESSAGES[code]);
  }
  assert.equal(slackLoadNotice(""), null);
  assert.equal(slackLoadNotice("?foo=bar"), null);
});

test("slack id validation and approver parsing", () => {
  assert.equal(isValidReviewChannelId("C123456"), true);
  assert.equal(isValidReviewChannelId("G9AB12"), true);
  assert.equal(isValidReviewChannelId("D123456"), false);
  assert.equal(isValidReviewChannelId("C_NOT_REAL"), false);

  const parsed = parseApproverIds("U123, U456  W789\nU123");
  assert.deepEqual(parsed, ["U123", "U456", "W789"]);
  assert.deepEqual(invalidApproverIds(parsed), []);
  assert.deepEqual(invalidApproverIds(["U123", "C123", "BAD"]), ["C123", "BAD"]);
});
