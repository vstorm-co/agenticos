import type { ActionRequest } from "@/types";
import type { ToolApproval } from "@/types/runs";

/**
 * The platform calls whose approval card has words of its own: a question about
 * the people or the thing, a verb on the button and what follows from a yes.
 */
export type ApprovalKind =
  "invite" | "publishAgent" | "publishWorkflow" | "share" | "visibility" | "publicLink" | "role";

/** The arguments each card names; a call that lacks one keeps the general card. */
const KINDS: Record<string, { kind: ApprovalKind; needs: readonly string[] }> = {
  agenticos_invite_member: { kind: "invite", needs: ["email"] },
  agenticos_publish_agent: { kind: "publishAgent", needs: ["agent_id"] },
  agenticos_publish_workflow: { kind: "publishWorkflow", needs: ["workflow_id"] },
  agenticos_share_resource: { kind: "share", needs: ["kind", "resource_id"] },
  agenticos_set_resource_visibility: {
    kind: "visibility",
    needs: ["kind", "resource_id", "visibility"],
  },
  agenticos_create_app_public_link: { kind: "publicLink", needs: ["artifact_id"] },
  agenticos_change_member_role: { kind: "role", needs: ["user_id", "role"] },
};

/**
 * The one kind every waiting call is, or null for a mix and for any other tool.
 *
 * `platform_call` is the server's mark, so a tool a binding named
 * `agenticos_invite_member` never borrows the platform's own words.
 */
export function approvalKind(actions: readonly ActionRequest[]): ApprovalKind | null {
  const kinds = actions.map((action) => {
    const known = Object.hasOwn(KINDS, action.tool_name) ? KINDS[action.tool_name] : undefined;
    const named = known?.needs.every((name) => {
      const value = action.args?.[name];
      return typeof value === "string" && value !== "";
    });
    // Sharing an app may only file a request with its owner, so "access starts
    // right away" would not be true of it.
    if (action.args?.kind === "apps") return null;
    return action.platform_call === true && known && named ? known.kind : null;
  });
  const [first] = kinds;
  return first != null && kinds.every((kind) => kind === first) ? first : null;
}

/** The kind a platform call is by its name alone, for a line that has no arguments. */
export function platformCallKind(toolName: string): ApprovalKind | null {
  return Object.hasOwn(KINDS, toolName) ? (KINDS[toolName]?.kind ?? null) : null;
}

/** Writes a person takes back in one step: their record keeps every earlier value. */
const TAKEN_BACK = new Set([
  "agenticos_add_virtual_table_record",
  "agenticos_update_virtual_table_record",
  "agenticos_upsert_virtual_table_record",
  "agenticos_create_virtual_table_view",
  "agenticos_update_virtual_table_view",
  "agenticos_set_default_virtual_table_view",
  "agenticos_comment_on_record",
  "agenticos_create_task",
  "agenticos_copy_task",
  "agenticos_update_task",
  "agenticos_create_context_file",
]);

/**
 * Whether a call is small enough for the one-line card.
 *
 * Only a single write of the platform's own that a person can take back. A task
 * or record write that may start an agent's work always asks, so it keeps the
 * whole card: the server says so in `always_asks`.
 */
export function isSmallApproval(actions: readonly ActionRequest[]): boolean {
  const [action] = actions;
  return (
    actions.length === 1 &&
    action?.platform_call === true &&
    action.always_asks !== true &&
    !action.subagent_name &&
    TAKEN_BACK.has(action.tool_name)
  );
}

/** The parked call as the chat's own approval card reads it, so both ask alike. */
export function requestOf(approval: ToolApproval): ActionRequest {
  return {
    id: approval.id,
    tool_call_id: approval.id,
    tool_name: approval.tool_id,
    args: approval.tool_args,
    capability_tool_id: approval.capability_tool_id,
    context: approval.context,
    account: approval.account,
    always_asks: approval.always_asks,
    platform_call: approval.platform_call,
    content_hidden: approval.content_hidden,
    may_approve: approval.may_approve,
    subagent_name: approval.subagent_name,
    subagent_agent_id: approval.subagent_agent_id,
  };
}
