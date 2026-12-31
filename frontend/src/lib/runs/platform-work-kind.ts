import type { useTranslations } from "next-intl";

import type { PlatformWorkKind } from "@/types/runs";

/** What a run list calls the same work, and names for the two kinds it has none for. */
const LABEL = {
  daily_briefing: "systemRoleBriefing",
  memory_maintenance: "systemRoleMaintenance",
  channel_decision: "systemRoleChannelDecision",
  follow_ups: "surfaceFollowUps",
  watch_check: "platformWorkWatchChecks",
  other: "platformWorkOther",
} as const satisfies Record<PlatformWorkKind, string>;

export function isPlatformWorkKind(value: string): value is PlatformWorkKind {
  return Object.hasOwn(LABEL, value);
}

export function platformWorkKindLabel(
  kind: PlatformWorkKind,
  t: ReturnType<typeof useTranslations<"pages.runs">>,
): string {
  return t(LABEL[kind]);
}
