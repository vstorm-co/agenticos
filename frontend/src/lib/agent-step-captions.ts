/**
 * Human-readable captions narrating what the agent is doing "under the hood"
 * while a tool runs. Used by the live agent-step animation to label each step
 * in plain language.
 *
 * The per-tool wording lives in `tool-catalog.ts` with the rest of what this side
 * knows about a tool - see the note there on why it is one table. What is left here
 * is the fallback for a name the catalog has never heard of: an MCP tool, or one a
 * binding renamed.
 *
 * Both functions take the caller's translator rather than holding copy, because a
 * module cannot call one and the catalog holds keys (#446). The namespace is
 * `chat.tools`: every caller renders inside the chat panel.
 */

import { toolEntry, type ApprovalSummary } from "./tool-catalog";

/** What a caller hands over: `useTranslations("chat.tools")`, narrowed to what is used. */
export type Translate = (key: string, values?: Record<string, string | number>) => string;

/** Prefix-based fallbacks for tools like `generate_*`, as `chat.tools` keys. */
const PREFIX_CAPTIONS: ReadonlyArray<readonly [string, string]> = [
  ["generate_", "generatingChart"],
  ["search_", "searching"],
  ["create_", "creating"],
  ["fetch_", "fetchingData"],
  ["get_", "lookingThatUp"],
  ["list_", "lookingThatUp"],
];

function humanizeToolName(name: string): string {
  const words = name.split("_").filter(Boolean);
  if (words.length === 0) return name;
  return words.map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ");
}

export function toolDisplayName(toolName: string, t: Translate): string {
  const key = toolEntry(toolName)?.displayNameKey;
  return key === undefined ? humanizeToolName(toolName) : t(key);
}

/**
 * Present-tense phrase describing what the agent is doing while `toolName` runs.
 * Falls back to "Running <Tool Name>" for unknown tools.
 */
export function toolCaption(toolName: string, t: Translate): string {
  const known = toolEntry(toolName)?.captionKey;
  if (known !== undefined) return t(known);
  for (const [prefix, key] of PREFIX_CAPTIONS) {
    if (toolName.startsWith(prefix)) return t(key);
  }
  return t("runningNamed", { name: humanizeToolName(toolName) });
}

/** The platform's own tools whose parked calls the server describes, by reserved name. */
const PLATFORM_APPROVAL_SUMMARIES: Partial<Record<string, ApprovalSummary>> = {
  agenticos_accept_improvement: {
    key: "approveAcceptImprovement",
    needs: ["agent", "attempt", "publish"],
  },
  agenticos_publish_agent: { key: "approvePublishAgent", needs: ["agent"] },
  agenticos_archive_agent: { key: "approveArchiveAgent", needs: ["agent"] },
  agenticos_archive_routine: { key: "approveArchiveRoutine", needs: ["agent", "named"] },
  agenticos_archive_knowledge_base: {
    key: "approveArchiveKnowledgeBase",
    needs: ["name", "bound"],
  },
  agenticos_archive_skill: { key: "approveArchiveSkill", needs: ["name", "bound"] },
  agenticos_archive_mcp_connection: {
    key: "approveArchiveMcpConnection",
    needs: ["name", "bound"],
  },
  agenticos_archive_workflow: { key: "approveArchiveWorkflow", needs: ["workflow"] },
  agenticos_archive_skill_fork: { key: "approveArchiveSkillFork", needs: ["fork", "skill"] },
  agenticos_deactivate_channel_bot: { key: "approveDeactivateChannelBot", needs: ["bot"] },
  agenticos_archive_watch: { key: "approveArchiveWatch", needs: ["watch"] },
  agenticos_update_knowledge_source: {
    key: "approveUpdateKnowledgeSource",
    needs: ["source", "base"],
  },
  agenticos_keep_resource: { key: "approveKeepResource", needs: ["name", "duration"] },
  agenticos_change_skill_version: {
    key: "approveChangeSkillVersion",
    needs: ["skill", "agent", "state"],
  },
  agenticos_accept_skill_improvement: {
    key: "approveAcceptSkillImprovement",
    needs: ["skill", "outcome"],
  },
  agenticos_start_eval_run: { key: "approveStartEvalRun", needs: ["agent", "dataset", "version"] },
  agenticos_propose_plan: { key: "approveProposePlan", needs: ["steps", "covered_count"] },
};

/**
 * The sentence an approval card leads with: what the parked call will do, in names.
 *
 * Looked up by the tool's stable id (`capability_tool_id`), not the name the model
 * called: a binding may rename `update_record`, and the renamed call is still that tool.
 * The platform's own tools have no such id; their reserved name (`toolName`) stands in.
 * Null - and the card draws what it always drew - for a call with no stable id, a tool
 * with no sentence, a call parked without a `context`, or one whose context lacks a
 * name the sentence needs.
 */
export function approvalSummary(
  capabilityToolId: string | null | undefined,
  context: Record<string, string> | null | undefined,
  t: Translate,
  toolName?: string,
): string | null {
  const summary =
    capabilityToolId == null
      ? toolName === undefined
        ? undefined
        : PLATFORM_APPROVAL_SUMMARIES[toolName]
      : toolEntry(capabilityToolId)?.approvalSummary;
  if (summary === undefined || context == null) return null;
  if (!summary.needs.every((name) => typeof context[name] === "string" && context[name] !== "")) {
    return null;
  }
  return t(summary.key, context);
}
