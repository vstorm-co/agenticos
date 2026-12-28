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
    eventType: "housekeeping_pause_planned",
    words: "prefHousekeepingPausePlanned",
  },
  {
    eventType: "housekeeping_digest",
    words: "prefHousekeepingDigest",
  },
  {
    eventType: "housekeeping_member_inactive",
    words: "prefHousekeepingMemberInactive",
  },
  {
    eventType: "resource_owner_changed",
    words: "prefResourceOwnerChanged",
  },
  {
    eventType: "routine_moved_with_agent",
    words: "prefRoutineMovedWithAgent",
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
    eventType: "memory_deadline_change",
    words: "prefMemoryDeadlineChange",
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
    eventType: "api_key_revocation",
    words: "prefApiKeyRevocation",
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
  {
    eventType: "table_cells_review",
    words: "prefTableCellsReview",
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

/**
 * Events offered in the inbox alone: no e-mail, push or chat platform. Mirrors the
 * backend's `_build_togglable_pairs`, which offers them nothing else.
 */
export const IN_APP_ONLY_EVENTS: ReadonlySet<string> = new Set(["memory_deadline_change"]);

/**
 * Whether the matrix draws a switch for this pair: every event offers every channel
 * but legacy e-mail, and an inbox-only event offers the inbox alone.
 */
export function offersChannel(eventType: string, channel: NotificationChannel): boolean {
  if (IN_APP_ONLY_EVENTS.has(eventType)) return channel === "in_app";
  if ((channel === "email" || channel === "push") && !sentByEmailOrPush(eventType, channel)) {
    return false;
  }
  return channel !== "email" || !LEGACY_EMAIL_EVENTS.has(eventType);
}

/**
 * Events whose sender writes only some of e-mail and push: a switch for the other
 * would change nothing. The weekly housekeeping digest is never pushed, and a routine
 * moved with its agent is told in the inbox alone.
 */
const EMAIL_OR_PUSH_SENT: Readonly<Record<string, readonly NotificationChannel[]>> = {
  housekeeping_digest: ["email"],
  routine_moved_with_agent: [],
};

function sentByEmailOrPush(eventType: string, channel: NotificationChannel): boolean {
  return EMAIL_OR_PUSH_SENT[eventType]?.includes(channel) ?? true;
}

/** The `channel` select value the copy keys on: the three fixed columns by name, any chat platform as `other`. */
export function channelSelector(
  channel: NotificationChannel,
): "in_app" | "email" | "push" | "other" {
  return channel === "in_app" || channel === "email" || channel === "push" ? channel : "other";
}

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
    PRESET_CHANNELS.filter((channel) => offersChannel(event.eventType, channel)).map((channel) => ({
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
