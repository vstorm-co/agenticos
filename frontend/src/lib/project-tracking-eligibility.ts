import type { Agent } from "@/types/agents";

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
