import type { useTranslations } from "next-intl";

const LABEL_KEYS = {
  channel_decision: "systemRoleChannelDecision",
  daily_briefing: "systemRoleBriefing",
  memory_maintenance: "systemRoleMaintenance",
} as const;

/** What the work of a platform role is called, or null for a run an agent did itself. */
export function systemRoleLabel(
  role: string | null | undefined,
  t: ReturnType<typeof useTranslations<"pages.runs">>,
): string | null {
  const key = LABEL_KEYS[role as keyof typeof LABEL_KEYS];
  return key === undefined ? null : t(key);
}
