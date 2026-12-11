import type { NotificationChannel } from "@/lib/notification-preferences-api";

interface PreferenceEvent {
  /** The backend's own `NotificationEventType` value. */
  eventType: string;
  /** Catalog key: the name, plus `Trigger` - the same suffix `OPTIONAL_EMAILS`
   * uses, so the three events that reuse those keys need no key of their own. */
  words: string;
}

export const CHANNEL_LABEL: Record<NotificationChannel, string> = {
  in_app: "inAppChannel",
  email: "emailChannel",
  push: "pushChannel",
  slack: "slackChannel",
  telegram: "telegramChannel",
  mattermost: "mattermostChannel",
  teams: "teamsChannel",
  sms: "smsChannel",
  imessage: "imessageChannel",
  discord: "discordChannel",
};

export const PREFERENCE_EVENTS: readonly PreferenceEvent[] = [
  {
    eventType: "run_completed",
    words: "prefRunCompleted",
  },
  {
    eventType: "run_failed",
    words: "prefRunFailed",
  },
  {
    eventType: "artifact_version_published",
    words: "prefArtifactVersionPublished",
  },
  {
    eventType: "resource_shared",
    words: "prefResourceShared",
  },
  {
    eventType: "mentioned",
    words: "prefMentioned",
  },
  {
    eventType: "budget_warning",
    words: "prefBudgetWarning",
  },
  {
    eventType: "mcp_server_down",
    words: "prefMcpServerDown",
  },
  {
    eventType: "mcp_server_recovered",
    words: "prefMcpServerRecovered",
  },
  {
    eventType: "eval_run_finished",
    words: "prefEvalRunFinished",
  },
  {
    eventType: "case_generation_finished",
    words: "prefCaseGenerationFinished",
  },
  {
    eventType: "improvement_finished",
    words: "prefImprovementFinished",
  },
  {
    eventType: "eval_suite_reevaluated",
    words: "prefSuiteReevaluated",
  },
  {
    eventType: "eval_suite_failed",
    words: "prefEvalSuiteFailed",
  },
  {
    eventType: "promotion_overridden",
    words: "prefPromotionOverridden",
  },
  {
    eventType: "shared_change_applied",
    words: "prefSharedChangeApplied",
  },
  {
    eventType: "ingestion_completed",
    words: "prefIngestionCompleted",
  },
  {
    eventType: "ingestion_failed",
    words: "prefIngestionFailed",
  },
  // The first three reuse `OPTIONAL_EMAILS`' own catalog keys: same event, same
  // name and trigger sentence, just this event's other channels rather
  // than its email one - `notify_budget_alerts` and friends above already
  // cover email, and `GET /notifications/preferences` never offers it again.
  {
    eventType: "budget_exceeded",
    words: "optionalBudget",
  },
  {
    eventType: "approval_requested",
    words: "optionalApprovals",
  },
  {
    eventType: "usage_report",
    words: "optionalUsage",
  },
  {
    eventType: "agent_usage_report",
    words: "prefAgentUsageReport",
  },
  {
    eventType: "suggestion",
    words: "prefSuggestion",
  },
  {
    eventType: "finding",
    words: "prefFinding",
  },
  {
    eventType: "capability_requested",
    words: "prefCapabilityRequested",
  },
  {
    eventType: "announcement",
    words: "prefAnnouncement",
  },
  {
    eventType: "workflow_input_requested",
    words: "prefWorkflowInputRequested",
  },
  {
    eventType: "workflow_notification",
    words: "prefWorkflowNotification",
  },
  {
    eventType: "workflow_log_alert",
    words: "prefWorkflowLogAlert",
  },
  {
    eventType: "artifact_owner_changed",
    words: "prefArtifactOwnerChanged",
  },
  {
    eventType: "artifact_share_requested",
    words: "prefArtifactShareRequested",
  },
  {
    eventType: "channel_binding_requested",
    words: "prefChannelBindingRequested",
  },
  {
    eventType: "channel_binding_decided",
    words: "prefChannelBindingDecided",
  },
  {
    eventType: "content_reported",
    words: "prefContentReported",
  },
];

/**
 * Events whose e-mail is still a legacy `notify_*` column, set in the card above
 * rather than here. Mirrors the backend's `LEGACY_EMAIL_COLUMN`.
 */
export const LEGACY_EMAIL_EVENTS: ReadonlySet<string> = new Set([
  "budget_exceeded",
  "approval_requested",
  "usage_report",
  "agent_usage_report",
]);

/** Whether the matrix draws a switch for this pair; every event offers every channel but legacy e-mail. */
export function offersChannel(eventType: string, channel: NotificationChannel): boolean {
  return channel !== "email" || !LEGACY_EMAIL_EVENTS.has(eventType);
}

/** The `channel` select value the copy keys on: the three fixed columns by name, any chat platform as `other`. */
export function channelSelector(
  channel: NotificationChannel,
): "in_app" | "email" | "push" | "other" {
  return channel === "in_app" || channel === "email" || channel === "push" ? channel : "other";
}
