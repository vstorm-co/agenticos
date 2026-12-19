import type { Agent } from "@/types/agents";
import { Perm, type Permission } from "@/types/permissions";

/** Tracking writes tasks. A table creation permission alone cannot do that. */
export function canSetUpTracker(
  can: (permission: Permission) => boolean,
  canEditTaskBoard: boolean | null | undefined,
): boolean {
  return (
    can(Perm.agentsCreate) &&
    can(Perm.agentsPublish) &&
    can(Perm.tablesCreate) &&
    (canEditTaskBoard ?? can(Perm.tablesEdit))
  );
}

/** Building a tracker copies configuration from an editable, runnable agent. */
export function canBaseTrackerOn(agent: Agent): boolean {
  return (
    agent.can_edit === true &&
    agent.can_run &&
    agent.status === "published" &&
    agent.current_version_id !== null &&
    !agent.workflow_id
  );
}
