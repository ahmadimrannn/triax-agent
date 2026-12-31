"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  CheckCircle2,
  MessageSquare,
  RefreshCw,
  Send,
  Unplug,
  XCircle,
} from "lucide-react";
import { toast } from "sonner";
import { ErrorState } from "@/components/dashboard/error-state";
import { PageHeader } from "@/components/dashboard/page-header";
import { PlatformMark } from "@/components/ui/platform-mark";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import {
  useSlackConnect,
  useSlackDisconnect,
  useSlackSettingsUpdate,
  useSlackStatus,
  useSlackTestReviewChannel,
} from "@/lib/api/queries";
import { formatDateTime } from "@/lib/format";
import {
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
} from "@/lib/slack-utils";

type LoadNotice = { kind: "success" | "error"; message: string };

export default function IntegrationsSettingsPage() {
  const statusQuery = useSlackStatus();
  const connectMutation = useSlackConnect();
  const disconnectMutation = useSlackDisconnect();
  const settingsMutation = useSlackSettingsUpdate();
  const testMutation = useSlackTestReviewChannel();

  const [notice, setNotice] = useState<LoadNotice | null>(null);
  const [reviewChannelEdit, setReviewChannelEdit] = useState<string | null>(
    null,
  );
  const [approversEdit, setApproversEdit] = useState<string | null>(null);
  const [disconnectOpen, setDisconnectOpen] = useState(false);

  const status = statusQuery.data;
  const cardState = getSlackCardState(status);
  const connected = cardState === "connected";
  const savedReviewChannel = (status?.review_channel_id ?? "").trim();
  const reviewChannel = reviewChannelEdit ?? status?.review_channel_id ?? "";
  const approversInput =
    approversEdit ?? (status?.approver_slack_user_ids ?? []).join(", ");

  // Read the OAuth redirect query flags once, then clean the query string.
  useEffect(() => {
    const query = window.location.search;
    const parsed = slackLoadNotice(query);
    if (parsed) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- one-time read of the OAuth redirect query string
      setNotice(parsed);
    }
    if (query) {
      const url = new URL(window.location.href);
      url.searchParams.delete("slack");
      url.searchParams.delete("slack_error");
      window.history.replaceState(
        {},
        "",
        `${url.pathname}${url.search}${url.hash}`,
      );
    }
  }, []);

  function handleConnect() {
    connectMutation.mutate(undefined, {
      onSuccess: (data) => {
        window.location.assign(data.authorize_url);
      },
      onError: (err) => toast.error(err.message),
    });
  }

  function handleDisconnect() {
    disconnectMutation.mutate(undefined, {
      onSuccess: () => {
        setDisconnectOpen(false);
        setReviewChannelEdit(null);
        setApproversEdit(null);
        toast.success("Slack disconnected.");
      },
      onError: (err) => toast.error(err.message),
    });
  }

  function handleSaveSettings() {
    const channel = reviewChannel.trim();
    if (channel && !isValidReviewChannelId(channel)) {
      toast.error(
        "Review channel id must start with C or G and use uppercase letters and digits.",
      );
      return;
    }
    const approvers = parseApproverIds(approversInput);
    const invalid = invalidApproverIds(approvers);
    if (invalid.length > 0) {
      toast.error(`Invalid Slack user id: ${invalid.join(", ")}`);
      return;
    }
    settingsMutation.mutate(
      {
        review_channel_id: channel || null,
        approver_slack_user_ids: approvers,
      },
      {
        onSuccess: (data) => {
          setReviewChannelEdit(data.review_channel_id ?? "");
          setApproversEdit((data.approver_slack_user_ids ?? []).join(", "));
          toast.success("Slack settings saved.");
        },
        onError: (err) => toast.error(err.message),
      },
    );
  }

  function handleTestReviewChannel() {
    if (reviewChannel.trim() !== savedReviewChannel) {
      toast.error("Save the review channel before sending a test message.");
      return;
    }
    if (!savedReviewChannel) {
      toast.error("Set a review channel first.");
      return;
    }
    testMutation.mutate(undefined, {
      onSuccess: (data) => {
        if (data.ok) {
          toast.success("Test message sent to the review channel.");
        } else {
          toast.error(data.error ?? "Slack test message failed.");
        }
      },
      onError: (err) => toast.error(err.message),
    });
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Integrations"
        description="Connect external channels so Triax can receive tickets and send approved replies."
        actions={
          <Button
            variant="outline"
            size="sm"
            render={<Link href="/dashboard/settings" />}
            className="gap-1.5"
          >
            Settings
          </Button>
        }
      />

      {notice && (
        <Alert
          variant={notice.kind === "error" ? "destructive" : undefined}
          className={
            notice.kind === "success"
              ? "border-status-success/30 bg-status-success/15 text-status-success"
              : undefined
          }
        >
          {notice.kind === "success" ? (
            <CheckCircle2 aria-hidden="true" />
          ) : (
            <XCircle aria-hidden="true" />
          )}
          <AlertTitle>
            {notice.kind === "success"
              ? "Slack connected"
              : "Slack connection failed"}
          </AlertTitle>
          <AlertDescription>{notice.message}</AlertDescription>
        </Alert>
      )}

      {statusQuery.isError && (
        <ErrorState
          message={statusQuery.error.message}
          onRetry={() => statusQuery.refetch()}
        />
      )}

      {shouldShowReconnectBanner(status) && (
        <Alert className="border-status-warning/30 bg-status-warning/15 text-status-warning">
          <RefreshCw aria-hidden="true" />
          <AlertTitle>{SLACK_RECONNECT_BANNER}</AlertTitle>
          <AlertDescription>
            {cardState === "needs_reauth"
              ? "Slack rejected the stored token. Reconnect the workspace to resume Slack events and review messages."
              : "This Slack workspace is disconnected. Reconnect it to receive messages again."}
            <div className="pt-2">
              <Button
                size="sm"
                onClick={handleConnect}
                disabled={connectMutation.isPending}
                className="gap-1.5"
              >
                <RefreshCw className="size-3.5" aria-hidden="true" />
                Connect Slack
              </Button>
            </div>
          </AlertDescription>
        </Alert>
      )}

      {shouldShowReviewChannelBanner(status) && (
        <Alert className="border-status-warning/30 bg-status-warning/15 text-status-warning">
          <XCircle aria-hidden="true" />
          <AlertTitle>No review channel set</AlertTitle>
          <AlertDescription>{SLACK_REVIEW_CHANNEL_BANNER}</AlertDescription>
        </Alert>
      )}

      {shouldShowHealthWarning(status) && (
        <Alert variant="destructive">
          <XCircle aria-hidden="true" />
          <AlertTitle>Slack warning</AlertTitle>
          <AlertDescription>{status?.health}</AlertDescription>
        </Alert>
      )}

      <Card>
        <CardHeader className="flex flex-row items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex size-9 items-center justify-center rounded-lg border bg-muted/50">
              <MessageSquare
                className="size-4 text-primary"
                aria-hidden="true"
              />
            </div>
            <div>
              <CardTitle className="flex items-center gap-2 text-base">
                <PlatformMark provider="slack" size={20} />
                Slack
              </CardTitle>
              <CardDescription className="text-xs">
                Receive channel messages, hold drafts for review, and post
                approved replies in the same thread.
              </CardDescription>
            </div>
          </div>
          {statusQuery.isPending ? (
            <Skeleton className="h-6 w-24 rounded-md" />
          ) : connected ? (
            <Badge className="gap-1 border-status-success/30 bg-status-success/15 text-status-success">
              <CheckCircle2 className="size-3" aria-hidden="true" />
              Connected
            </Badge>
          ) : cardState === "needs_reauth" ? (
            <Badge className="gap-1 border-status-warning/30 bg-status-warning/15 text-status-warning">
              <RefreshCw className="size-3" aria-hidden="true" />
              Needs reauth
            </Badge>
          ) : (
            <Badge variant="outline" className="gap-1 text-muted-foreground">
              <XCircle className="size-3" aria-hidden="true" />
              Not connected
            </Badge>
          )}
        </CardHeader>

        <CardContent className="space-y-5 text-sm">
          {statusQuery.isPending ? (
            <Skeleton className="h-40 w-full" />
          ) : !connected ? (
            <div className="space-y-3">
              <p className="text-muted-foreground">
                Connect a Slack workspace to let Triax create tickets from
                channel messages and send approved replies in the original
                thread.
              </p>
              <Button
                size="sm"
                onClick={handleConnect}
                disabled={connectMutation.isPending}
                className="gap-1.5"
              >
                <MessageSquare className="size-3.5" aria-hidden="true" />
                Connect Slack
              </Button>
            </div>
          ) : (
            <>
              {status?.email_scope_reconnect_required && (
                <div className="rounded-md border p-3">
                  <p>
                    This workspace needs to reconnect to grant access to user
                    email addresses for customer matching.
                  </p>
                  <Button
                    className="mt-2"
                    variant="outline"
                    size="sm"
                    onClick={handleConnect}
                    disabled={connectMutation.isPending}
                  >
                    Reconnect Slack
                  </Button>
                </div>
              )}
              <div className="grid grid-cols-1 gap-3 border-b pb-4 md:grid-cols-2">
                <div>
                  <p className="text-xs text-muted-foreground">Workspace</p>
                  <p className="font-medium">{status?.team_name || "-"}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Connected</p>
                  <p className="font-medium">
                    {formatDateTime(status?.connected_at)}
                  </p>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-4">
                <Field>
                  <FieldLabel htmlFor="slack-review-channel">
                    Review channel id
                  </FieldLabel>
                  <div className="flex flex-col gap-2 sm:flex-row">
                    <Input
                      id="slack-review-channel"
                      value={reviewChannel}
                      onChange={(event) =>
                        setReviewChannelEdit(event.target.value)
                      }
                      placeholder="C0123456789"
                      className="font-mono"
                    />
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={handleTestReviewChannel}
                      disabled={testMutation.isPending}
                      className="gap-1.5"
                    >
                      <Send className="size-3.5" aria-hidden="true" />
                      Send test message
                    </Button>
                  </div>
                  <FieldDescription>
                    Private review channel id where held drafts and
                    Approve/Reject buttons are posted.
                  </FieldDescription>
                </Field>

                <Field>
                  <FieldLabel htmlFor="slack-approvers">
                    Approver Slack user ids
                  </FieldLabel>
                  <Textarea
                    id="slack-approvers"
                    rows={2}
                    value={approversInput}
                    onChange={(event) => setApproversEdit(event.target.value)}
                    placeholder="U01234567, U07654321"
                    className="font-mono"
                  />
                  <FieldDescription>
                    Slack member ids, separated by commas or spaces. In Slack
                    open a member&apos;s profile, choose More, then Copy member
                    ID. The installer is added automatically.
                  </FieldDescription>
                </Field>

                <div className="flex flex-wrap items-center justify-between gap-2">
                  <Button
                    size="sm"
                    onClick={handleSaveSettings}
                    disabled={settingsMutation.isPending}
                    className="gap-1.5"
                  >
                    Save Slack settings
                  </Button>
                  <Button
                    variant="destructive"
                    size="sm"
                    onClick={() => setDisconnectOpen(true)}
                    className="gap-1.5"
                  >
                    <Unplug className="size-3.5" aria-hidden="true" />
                    Disconnect
                  </Button>
                </div>
              </div>
            </>
          )}
        </CardContent>
      </Card>

      <AlertDialog open={disconnectOpen} onOpenChange={setDisconnectOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Disconnect Slack?</AlertDialogTitle>
            <AlertDialogDescription>
              Triax will revoke the stored bot token and stop receiving messages
              from this workspace. You can reconnect later without losing your
              review settings.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={handleDisconnect}
              disabled={disconnectMutation.isPending}
              className="bg-destructive text-primary-foreground hover:bg-destructive/90"
            >
              Disconnect
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
