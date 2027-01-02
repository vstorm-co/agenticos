import { TOOL_CATALOG } from "./tool-catalog";
import type { ToolIdentity } from "./tool-identity";
import type { EnvironmentExecutionTarget } from "./conversation-environments-api";

export interface WorkspaceActivity {
  id: string;
  runId?: string;
  scope: string;
  panel: "browser" | "desktop";
  settled: boolean;
  /** A fresh legacy browser frame routes to its run-owned view, not a managed admission. */
  legacyBrowserCallId?: string;
}

/** Names are user-editable and MCP tools may share them; only registry identity is trusted. */
export function activityPanel(call: ToolIdentity): WorkspaceActivity["panel"] | null {
  if (!call.tool_id || call.presentation_kind === "generic") return null;
  return TOOL_CATALOG[call.tool_id]?.workspacePanel ?? null;
}

export function workspaceActivityScope(
  owner: string | null,
  actor: string | null,
  organization: string | null,
  conversation: string | null,
  agent: string | null,
  target: EnvironmentExecutionTarget,
): string {
  return JSON.stringify([owner, actor, organization, conversation, agent, target]);
}
