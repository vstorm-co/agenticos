import type { NotificationChannel } from "@/lib/notification-preferences-api";

interface PreferenceEvent {
  /** The backend's own `NotificationEventType` value. */
  eventType: string;
  /** Catalog key: the name, plus `Trigger` - the same suffix `OPTIONAL_EMAILS`
   * uses, so the three events that reuse those keys need no key of their own. */
  words: string;
  /** Which channels `GET /notifications/preferences` offers for this event -
   * a subset of `["in_app", "email", "push"]`, per Decision 4's togglable-pairs rule. */
  channels: readonly NotificationChannel[];
  chat?: false;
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
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "run_failed",
    words: "prefRunFailed",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "artifact_version_published",
    words: "prefArtifactVersionPublished",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "resource_shared",
    words: "prefResourceShared",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "mentioned",
    words: "prefMentioned",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "budget_warning",
    words: "prefBudgetWarning",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "mcp_server_down",
    words: "prefMcpServerDown",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "mcp_server_recovered",
    words: "prefMcpServerRecovered",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "eval_run_finished",
    words: "prefEvalRunFinished",
    channels: ["in_app", "email"],
  },
  {
    eventType: "case_generation_finished",
    words: "prefCaseGenerationFinished",
    channels: ["in_app", "email"],
  },
  {
    eventType: "improvement_finished",
    words: "prefImprovementFinished",
    channels: ["in_app", "email"],
  },
  {
    eventType: "eval_suite_reevaluated",
    words: "prefSuiteReevaluated",
    channels: ["in_app", "email"],
  },
  {
    eventType: "eval_suite_failed",
    words: "prefEvalSuiteFailed",
    channels: ["in_app", "email"],
  },
  {
    eventType: "promotion_overridden",
    words: "prefPromotionOverridden",
    channels: ["in_app", "email"],
  },
  {
    eventType: "shared_change_applied",
    words: "prefSharedChangeApplied",
    channels: ["in_app", "email"],
  },
  {
    eventType: "ingestion_completed",
    words: "prefIngestionCompleted",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "ingestion_failed",
    words: "prefIngestionFailed",
    channels: ["in_app", "email", "push"],
  },
  // These three reuse `OPTIONAL_EMAILS`' own catalog keys: same event, same
  // name and trigger sentence, just this event's *in-app* channel rather
  // than its email one - `notify_budget_alerts` and friends above already
  // cover email, and `GET /notifications/preferences` never offers it again.
  {
    eventType: "budget_exceeded",
    words: "optionalBudget",
    channels: ["in_app", "push"],
  },
  {
    eventType: "approval_requested",
    words: "optionalApprovals",
    channels: ["in_app", "push"],
  },
  {
    eventType: "usage_report",
    words: "optionalUsage",
    channels: ["in_app", "push"],
  },
  {
    eventType: "agent_usage_report",
    words: "prefAgentUsageReport",
    channels: ["in_app", "push"],
  },
  {
    eventType: "suggestion",
    words: "prefSuggestion",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "finding",
    words: "prefFinding",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "capability_requested",
    words: "prefCapabilityRequested",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "announcement",
    words: "prefAnnouncement",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "workflow_input_requested",
    words: "prefWorkflowInputRequested",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "workflow_notification",
    words: "prefWorkflowNotification",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "memory_deadline_change",
    words: "prefMemoryDeadlineChange",
    channels: ["in_app"],
    chat: false,
  },
  {
    eventType: "workflow_log_alert",
    words: "prefWorkflowLogAlert",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "artifact_owner_changed",
    words: "prefArtifactOwnerChanged",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "artifact_share_requested",
    words: "prefArtifactShareRequested",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "channel_binding_requested",
    words: "prefChannelBindingRequested",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "channel_binding_decided",
    words: "prefChannelBindingDecided",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "content_reported",
    words: "prefContentReported",
    channels: ["in_app", "email", "push"],
  },
  {
    eventType: "table_cells_review",
    words: "prefTableCellsReview",
    channels: ["in_app", "email", "push"],
  },
];

/**
 * What a preset writes. "all" turns every offered email and push channel on;
 * "important" keeps only the events that ask something of the person or say something
 * broke, so a phone buzzes for those alone. The in-app inbox stays on in both - it is
 * where everything can still be read - and a chat platform's column is left as it is.
 */
export type NotificationPreset = "all" | "important";
export const NOTIFICATION_PRESETS = [
  "all",
  "important",
] as const satisfies readonly NotificationPreset[];

export const IMPORTANT_EVENTS: ReadonlySet<string> = new Set([
  "run_failed",
  "mentioned",
  "budget_warning",
  "budget_exceeded",
  "approval_requested",
  "mcp_server_down",
  "ingestion_failed",
  "eval_suite_failed",
  "workflow_input_requested",
  "workflow_log_alert",
  "capability_requested",
  "artifact_share_requested",
  "channel_binding_requested",
  "content_reported",
  "table_cells_review",
]);

const PRESET_CHANNELS = [
  "in_app",
  "email",
  "push",
] as const satisfies readonly NotificationChannel[];

export function presetPairs(
  preset: NotificationPreset,
): { event_type: string; channel: NotificationChannel; enabled: boolean }[] {
  return PREFERENCE_EVENTS.flatMap((event) =>
    PRESET_CHANNELS.filter((channel) => event.channels.includes(channel)).map((channel) => ({
      event_type: event.eventType,
      channel,
      enabled: channel === "in_app" || preset === "all" || IMPORTANT_EVENTS.has(event.eventType),
    })),
  );
}

/** The preset the stored switches match, or null when somebody set them by hand. */
export function matchingPreset(
  isEnabled: (eventType: string, channel: NotificationChannel) => boolean,
): NotificationPreset | null {
  return (
    NOTIFICATION_PRESETS.find((preset) =>
      presetPairs(preset).every(
        (pair) => isEnabled(pair.event_type, pair.channel) === pair.enabled,
      ),
    ) ?? null
  );
}
