type SystemRoleKey = "systemRoleChannelDecision" | "systemRoleBriefing" | "systemRoleMaintenance";

const SYSTEM_ROLES: Partial<Record<string, SystemRoleKey>> = {
  channel_decision: "systemRoleChannelDecision",
  daily_briefing: "systemRoleBriefing",
  memory_maintenance: "systemRoleMaintenance",
};

/**
 * What to call a run the platform did in a role of its own, as a key under `pages.runs`.
 *
 * Such a run is recorded under an ordinary agent whose instructions never ran, so
 * neither that agent nor the surface says what it was. Null for every other run.
 */
export function systemRoleKey(role: string | null | undefined): SystemRoleKey | null {
  return (role && SYSTEM_ROLES[role]) || null;
}
