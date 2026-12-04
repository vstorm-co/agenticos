/**
 * Edits to an agent spec that more than one control has to agree on.
 *
 * Kept out of the Builder page because each of these is a rule about the spec
 * rather than about a form: three separate controls now switch capabilities on
 * and off, and a binding assembled slightly differently by one of them is a
 * binding the server validates slightly differently.
 */

import type { FieldProblem } from "@/lib/api-error";
import type {
  AgentSpec,
  AgentVersion,
  CapabilityBindingSpec,
  NotificationSpec,
  OrgMcpServerRef,
  SpecialistSpec,
  SubagentRef,
  SubagentsConfig,
} from "@/types/agents";

/** The capability that turns bound skills into tools the model can call. */
export const SKILLS_ID = "skills";

/** The capability that publishes pages, and the bundled skill that teaches it to build them. */
export const ARTIFACTS_ID = "artifacts";
/** The `ask_user` capability, on by default in every new agent (#2064). */
export const ASK_USER_ID = "ask_user";
export const ARTIFACT_PAGES_SKILL = "artifact-pages";

/** The capability that draws in the conversation, and the bundled skill that teaches it how. */
export const VISUALS_ID = "visuals";
export const VISUAL_DESIGN_SKILL = "visual-design";

/** The capability that draws a chart natively - the form a table of numbers takes next (#2302). */
export const CHARTS_ID = "charts";

/**
 * The bundled skill each capability is better with, by capability id.
 *
 * Offered in the capability's own panel, where the work it teaches happens, so
 * nobody has to know to look for it in the Skills tab.
 */
export const COMPANION_SKILLS: Readonly<Record<string, string>> = {
  [ARTIFACTS_ID]: ARTIFACT_PAGES_SKILL,
  [VISUALS_ID]: VISUAL_DESIGN_SKILL,
};

/** The capability that searches the collections bound in `collection_ids`. */
export const KNOWLEDGE_ID = "knowledge";

/**
 * The capability that draws, which has a section of its own.
 *
 * Its model is a provider *and* a model - and for OpenAI a third choice, the one
 * the tool draws with - where a generated form has one field and whatever the
 * schema enumerated. Which providers can draw at all is derived from the SDK and
 * served by the API, so the panel asks rather than lists.
 */
export const IMAGE_GENERATION_ID = "image_generation";
/** The virtual terminal, whose folders each pick a service and an account (#2191). */
export const MIRAGE_ID = "mirage";
/** Reads and writes Virtual Tables - its grants are drawn by a panel of their own. */
export const WORKFLOWS_ID = "workflows";
export const TEXT_TO_SPEECH_ID = "text_to_speech";
export const VIDEO_GENERATION_ID = "video_generation";
export const CODING_AGENT_ID = "coding_agent";

function initialCapabilityConfig(capabilityId: string): CapabilityBindingSpec["config"] {
  if (capabilityId === "computer_use")
    return { desktop: "sandbox", session_lifetime: "conversation", session_idle_seconds: 900 };
  if (capabilityId === "browser_use")
    return { session_lifetime: "conversation", session_idle_seconds: 900 };
  return {};
}

/**
 * The binding a capability would get if somebody switched it on.
 *
 * So the detail panel has something to render for a capability nobody has
 * granted yet: its controls are shown at their real values and left inert, and
 * the switch that grants it is on the panel too. Deliberately the same shape
 * `withCapability` creates, and deliberately never passed to a change handler -
 * it is what the panel *would* be configuring, shown so the decision can be made
 * on the real thing rather than on an abridgement.
 */
export function unboundBinding(capabilityId: string): CapabilityBindingSpec {
  return {
    id: capabilityId,
    config: initialCapabilityConfig(capabilityId),
    approval: "required",
    tool_approval: {},
    tool_overrides: {},
    secret_id: null,
    enabled: false,
  };
}

/**
 * The alert block an agent has when nothing has said otherwise.
 *
 * Mirrors the defaults in `backend/app/agents/spec.py`, and exists for the one
 * case where the client has to know them: an agent created in this session has
 * not been round-tripped through the API yet, so its spec carries no block at
 * all. Rendering "nothing is set" for an agent that will in fact mail the admins
 * would be the wrong answer to the only question this panel asks.
 *
 * The server is still the authority. This is never sent on its own - it is what
 * the form starts from, and what it saves is whatever the form then holds.
 */
export const DEFAULT_NOTIFICATIONS: NotificationSpec = {
  budget: { enabled: true, to: ["admins", "owner"], user_ids: [] },
  approvals: { enabled: true, to: ["initiator", "admins"], user_ids: [] },
  usage: { enabled: false, to: ["admins", "owner"], user_ids: [] },
};

/** The capability configured with the model settings - it contributes no tools. */
export const THINKING_ID = "thinking";

/**
 * The workspace capability, which has a section of its own.
 *
 * Every other capability answers "may this agent do X". This one answers "where
 * does it keep things, and who else can read them" - four choices with
 * different infrastructure behind them, one of which shares files between
 * people. A row in the capability picker would present that as the same kind of
 * decision as switching on a chart tool.
 */
export const SANDBOX_ID = "sandbox";

/**
 * The capabilities that reach one person's own things - their notes, their past
 * conversations. A schedule or an event reaches them only when it acts as the
 * person who made it, and conversation search never (#2027).
 */
export const PERSONAL_CAPABILITIES: readonly string[] = ["memory_files", "conversation_search"];

/**
 * The memory-files capability, whose panel carries one action as well as settings.
 *
 * There is no memory tab and no browsing surface: what an agent wrote down about
 * a named colleague is not a screen an operator pages through, and standing
 * knowledge somebody *wants* an agent to have belongs in context files (#1470).
 * What is left is clearing, which lives in the panel of the capability that keeps
 * the notes.
 */
export const MEMORY_FILES_ID = "memory_files";

/**
 * The bindings with one capability switched on or off.
 *
 * Switching one on that is already on returns the list untouched, so a caller
 * cannot reset somebody's configuration by asking for a state it is already in.
 */
export function withCapability(
  bindings: CapabilityBindingSpec[],
  capabilityId: string,
  on: boolean,
): CapabilityBindingSpec[] {
  if (!on)
    return withoutSharedCapability(
      bindings.filter((binding) => binding.id !== capabilityId),
      capabilityId,
    );
  if (bindings.some((binding) => binding.id === capabilityId)) return bindings;
  return [
    ...bindings,
    {
      id: capabilityId,
      config: initialCapabilityConfig(capabilityId),
      approval: "required",
      tool_approval: {},
      tool_overrides: {},
      // Nothing chosen yet, which is what the settings say out loud for a
      // capability that needs one: it is the state publishing refuses, and it
      // is reached by switching the capability on.
      secret_id: null,
      enabled: true,
    },
  ];
}

/** Replace a capability's settings without moving or adding a binding. */
export function withCapabilitySettings(
  bindings: readonly CapabilityBindingSpec[],
  updated: CapabilityBindingSpec,
  published: readonly CapabilityBindingSpec[] | undefined,
): CapabilityBindingSpec[] {
  const publishedToolSearch =
    updated.id === "tool_search" && updated.config.strategy === "auto"
      ? published?.find((binding) => binding.id === updated.id)
      : undefined;
  const inheritsAuto =
    publishedToolSearch !== undefined && !Object.hasOwn(publishedToolSearch.config, "strategy");

  const changed = bindings.map((binding) => {
    if (binding.id !== updated.id) return binding;
    if (!inheritsAuto || binding.config.strategy === "auto") return updated;

    // Returning to Auto restores the published omission, not an explicit override.
    // Keep this specific to Tool search: other capability defaults can depend on
    // sibling fields and mean something different when explicitly set.
    const { strategy: _implicit, ...config } = updated.config;
    return { ...updated, config };
  });
  return updated.enabled ? changed : withoutSharedCapability(changed, updated.id);
}

/** Removing a binding also withdraws that explicit delegation grant, in the same edit. */
function withoutSharedCapability(
  bindings: CapabilityBindingSpec[],
  capabilityId: string,
): CapabilityBindingSpec[] {
  return bindings.map((binding) => {
    const shared = binding.config.share_with_delegates;
    if (binding.id !== SUBAGENTS_ID || !Array.isArray(shared) || !shared.includes(capabilityId))
      return binding;
    return {
      ...binding,
      config: {
        ...binding.config,
        share_with_delegates: shared.filter((id: unknown) => id !== capabilityId),
      },
    };
  });
}

/** Enable MCP deferral while preserving existing Tool search settings and exclusions. */
export function enableMcpToolSearch(bindings: CapabilityBindingSpec[]): CapabilityBindingSpec[] {
  return withCapability(bindings, "tool_search", true).map((binding) =>
    binding.id === "tool_search"
      ? { ...binding, enabled: true, config: { ...binding.config, defer_mcp_servers: true } }
      : binding,
  );
}

/**
 * Bind skills, and the capability that can read them, as one decision.
 *
 * `skill_ids` resolves the skills into the run's resources; the `skills`
 * capability is what turns them into tools the model can call. Bound without
 * it, the skills were fetched and then thrown away - an agent that silently
 * knew nothing, with nothing anywhere saying why. Nobody wants one half of
 * this, so one function owns both.
 */
export function withSkills(
  // Widened from `AgentSpec` to what this actually reads, so an inline
  // specialist - which binds skills and the capability that reads them exactly
  // as an agent does - gets the same rule rather than a second copy of it.
  spec: { capabilities: CapabilityBindingSpec[] },
  skillIds: string[],
): Pick<AgentSpec, "skill_ids" | "capabilities"> {
  return {
    skill_ids: skillIds,
    capabilities: withCapability(spec.capabilities, SKILLS_ID, skillIds.length > 0),
  };
}

/**
 * Switch on the visuals capability with the skill that teaches it to draw (#2171).
 *
 * The house style and the worked templates are what make a drawing look designed
 * rather than generated, and an author switching on drawing has no reason to want
 * it without them - so the skill comes along, with the Skills capability that
 * reads it. Left alone when the organization has no such skill: there is nothing
 * to bind, and the drawing still works. Switching visuals off leaves the skill
 * bound - that is the Skills tab's to undo.
 *
 * Charts come along too (#2302): the skill tells the agent to answer numbers with
 * a native chart rather than a hand-drawn one, which needs `create_chart`. Only
 * when the agent has no charts binding at all - one an author switched off stays off.
 */
export function withVisuals(
  spec: Pick<AgentSpec, "capabilities" | "skill_ids">,
  skills: readonly { id: string; name: string }[],
): Pick<AgentSpec, "skill_ids" | "capabilities"> {
  const capabilities = withCapability(
    withCapability(spec.capabilities, VISUALS_ID, true),
    CHARTS_ID,
    true,
  );
  const design = skills.find((skill) => skill.name === VISUAL_DESIGN_SKILL);
  if (design === undefined) return { skill_ids: spec.skill_ids, capabilities };
  // Through `withSkills` even when the skill is already bound: it may be bound
  // with the Skills capability since switched off, which reads nothing.
  const bound = spec.skill_ids.includes(design.id)
    ? spec.skill_ids
    : [...spec.skill_ids, design.id];
  return withSkills({ capabilities }, bound);
}

/** The capability that injects bound context files and exposes the linked ones. */
export const CONTEXT_ID = "context";

/**
 * Bind context files, and the capability that reaches them, as one decision.
 *
 * `context_ids` resolves the files into the run's resources; the `context`
 * capability is what injects the `inject`-mode ones and exposes a read tool for
 * the `link`-mode ones. Bound without it, the files were fetched and discarded -
 * the same silent half a skill binding avoids - so one function owns both. The
 * mode lives on each file, not here, so switching the capability on covers both.
 */
export function withContextFiles(
  spec: { capabilities: CapabilityBindingSpec[] },
  contextIds: string[],
): Pick<AgentSpec, "context_ids" | "capabilities"> {
  return {
    context_ids: contextIds,
    capabilities: withCapability(spec.capabilities, CONTEXT_ID, contextIds.length > 0),
  };
}

/**
 * The delegation capability, which has a section of its own.
 *
 * Its configuration is three unrelated things - a list of published agents
 * pinned to versions, a list of specialists that are not versioned at all, and
 * the policy bounding both - and only the third is a set of fields a generated
 * form can render.
 */
export const SUBAGENTS_ID = "subagents";

/** What the delegation capability does when nothing has said otherwise. */
export const DEFAULT_SUBAGENTS_CONFIG: SubagentsConfig = {
  inline: [],
  allow_any_agent: false,
  mode: "sync",
  allow_dynamic: false,
  max_depth: 1,
  max_fanout: 3,
  max_result_chars: 2000,
  share_with_delegates: [],
};

/**
 * A binding's config as delegation reads it, with the shipped defaults filled in.
 *
 * Mirrors `SubagentsConfig` in `backend/app/agents/capabilities/subagents/`, and
 * exists for the one case the server cannot cover: a binding switched on in this
 * session carries `{}`, and rendering "no specialists, depth 0, no mode" for an
 * agent that will in fact delegate once, synchronously, is the wrong answer to
 * every question the panel asks.
 */
export function readSubagentsConfig(binding: CapabilityBindingSpec | undefined): SubagentsConfig {
  const config = { ...DEFAULT_SUBAGENTS_CONFIG, ...(binding?.config as Partial<SubagentsConfig>) };
  // A binding's config is stored as written, so a specialist from a template
  // or an imported YAML holds only the fields its author set - and the panel
  // reads every one of them. Filled here, once, rather than guarded at each read.
  return {
    ...config,
    // Draft configs are saved before publish-time schema validation. Display only
    // IDs here; the panel offers explicit repair without rewriting stored JSON.
    share_with_delegates: Array.isArray(config.share_with_delegates)
      ? [
          ...new Set(
            config.share_with_delegates.filter(
              (id: unknown): id is string => typeof id === "string",
            ),
          ),
        ]
      : [],
    inline: config.inline.map((specialist) => ({ ...newSpecialist(), ...specialist })),
  };
}

/** A specialist with nothing filled in, which is what "add one" produces. */
export function newSpecialist(): SpecialistSpec {
  return {
    name: "",
    description: "",
    instructions: "",
    model_profile_id: null,
    model_settings: {},
    capabilities: [],
    collection_ids: [],
    skill_ids: [],
    context_ids: [],
    max_steps: null,
    preferred_mode: null,
  };
}

/** What the parent's model may address a specialist by - it becomes a tool argument. */
const SPECIALIST_NAME_PATTERN = /^[a-zA-Z0-9_-]+$/;

/**
 * Why this specialist name will not do, as a catalog key, or null when it will.
 *
 * A key rather than a sentence, for the reason `toolNameError` is: this is a pure
 * function called from a form field and from its own tests, and threading a
 * translator through it would put the words further from the catalog.
 */
export function specialistNameError(name: string): string | null {
  if (name.length === 0) return "specialistNameBlank";
  if (name.length > 64) return "specialistNameTooLong";
  if (!SPECIALIST_NAME_PATTERN.test(name)) return "specialistNamePattern";
  return null;
}

/**
 * Names claimed more than once across the delegates and the specialists.
 *
 * The parent's model addresses every subagent by name, so two things answering
 * to one name means the model cannot say which it meant and the second shadows
 * the first. Publishing refuses it; saying so here is what stops somebody
 * finding out from a failed publish half an hour later.
 *
 * Delegate names are the delegates' own handles - an agent's slug, which is what
 * the runtime resolves a `SubagentRef` to.
 */
export function delegationNameClashes(
  delegateNames: readonly string[],
  specialists: readonly SpecialistSpec[],
): Set<string> {
  const seen = new Set<string>();
  const clashes = new Set<string>();
  for (const name of [...delegateNames, ...specialists.map((entry) => entry.name)]) {
    if (name === "") continue;
    if (seen.has(name)) clashes.add(name);
    seen.add(name);
  }
  return clashes;
}

/** Agents pinned more than once, which the spec's own validator refuses. */
export function duplicateDelegateIds(subagents: readonly SubagentRef[]): Set<string> {
  const seen = new Set<string>();
  const duplicates = new Set<string>();
  for (const ref of subagents) {
    if (seen.has(ref.agent_id)) duplicates.add(ref.agent_id);
    seen.add(ref.agent_id);
  }
  return duplicates;
}

/**
 * How a pin stands against the delegate's own history.
 *
 * `gone` is the one worth spelling out: a pin whose version no longer exists
 * fails the run, loudly, naming the delegate - never a quiet fall back to the
 * current version, because the reason to pin is that nothing changes without a
 * decision.
 */
export type PinStatus =
  | { kind: "unknown" }
  | { kind: "current"; version: number }
  | { kind: "behind"; version: number; latest: number; by: number }
  | { kind: "gone" };

/**
 * How many versions the history holds at most.
 *
 * `list_versions` in `backend/app/repositories/agent.py` takes `limit: int = 50`
 * and the route passes no override, so a pin older than fifty publishes is
 * absent from a history that is nonetheless complete as far as it goes. It reads
 * as `unknown` rather than as `gone`: "this version was deleted" and "this
 * version is off the end of the page I could read" have different fixes, and
 * only one of them is true.
 */
export const VERSION_HISTORY_LIMIT = 50;

/**
 * Where a pinned version sits relative to what the delegate publishes now.
 *
 * Reads the agent's `current_version_id` rather than the highest number in the
 * list, because that is what a run of the unpinned agent would use - a rollback
 * publishes a new version rather than moving the pointer back, so the two agree,
 * and trusting the pointer means this keeps telling the truth if they ever stop
 * agreeing.
 */
export function pinStatus(
  versions: readonly AgentVersion[],
  pinnedVersionId: string,
  currentVersionId: string | null,
): PinStatus {
  // Before anything is looked up. An empty history is a request in flight or one
  // that was refused, and every published agent has at least one version - so
  // reading it as "the pinned version is gone" would flash the worst verdict
  // this function has onto every row on every load.
  if (versions.length === 0) return { kind: "unknown" };
  const pinned = versions.find((version) => version.id === pinnedVersionId);
  if (pinned === undefined) {
    return versions.length >= VERSION_HISTORY_LIMIT ? { kind: "unknown" } : { kind: "gone" };
  }
  if (pinned.id === currentVersionId) return { kind: "current", version: pinned.version };
  const current = versions.find((version) => version.id === currentVersionId);
  if (current === undefined) return { kind: "unknown" };
  return {
    kind: "behind",
    version: pinned.version,
    latest: current.version,
    by: current.version - pinned.version,
  };
}

/**
 * What publish validation said about one capability's configuration form.
 *
 * `validate_spec` reports every problem in a spec at once, so its `fields`
 * arrive as one flat list of paths, and the path is what says which of the
 * forms on the page a field name belongs to. Two things follow from matching
 * the whole prefix rather than the leaf. A `default_top_k` refused on one
 * capability is not marked on every other card that has one. And a capability
 * configured inside a delegate is reported under
 * `specialists.researcher.capabilities.…`, which is not this card either - the
 * Builder renders one form per specialist, and they configure the same
 * capabilities as their parent.
 *
 * Empty for a capability nothing was said about, which is the ordinary case -
 * most publish problems are broken references with no input to mark at all.
 */
export function capabilityConfigErrors(
  problems: readonly FieldProblem[],
  capabilityId: string,
): Readonly<Record<string, string>> {
  const prefix = `capabilities.${capabilityId}.config.`;
  const errors: Record<string, string> = {};
  for (const problem of problems) {
    if (!problem.field.startsWith(prefix)) continue;
    errors[problem.field.slice(prefix.length)] = problem.message;
  }
  return errors;
}

/** Something an organization owns that an agent can be given from where it lives. */
export interface AgentResourceRef {
  /** `mcp` is one of the organization's MCP connections, by its id. */
  kind: "skill" | "context" | "collection" | "mcp";
  id: string;
}

/**
 * The spec with one more resource bound, and the capability that reads it on.
 *
 * What "Add to an agent" on a skill, a context file, a knowledge base or one of
 * the organization's MCP servers writes (#2075): the same binding the Builder
 * writes, so an agent given a knowledge base from its page can search it rather
 * than holding an id nothing reads. Binding one already bound changes nothing.
 */
export function withResource(spec: AgentSpec, resource: AgentResourceRef): AgentSpec {
  if (resource.kind === "mcp") {
    if (hasResource(spec, resource)) return spec;
    // Every tool the connection allows, under the default approval policy: the
    // Builder narrows either, and a server bound here is one somebody chose.
    const bound: OrgMcpServerRef = {
      account: "organization",
      connection_id: resource.id,
      allowed_tools: null,
      approval: "writes",
    };
    return { ...spec, mcp_servers: [...spec.mcp_servers, bound] };
  }
  const add = (ids: string[]) => (ids.includes(resource.id) ? ids : [...ids, resource.id]);
  if (resource.kind === "skill") return { ...spec, ...withSkills(spec, add(spec.skill_ids)) };
  if (resource.kind === "context") {
    return { ...spec, ...withContextFiles(spec, add(spec.context_ids)) };
  }
  return {
    ...spec,
    collection_ids: add(spec.collection_ids),
    capabilities: withCapability(spec.capabilities, KNOWLEDGE_ID, true),
  };
}

/** Whether a spec already holds this resource. */
export function hasResource(spec: AgentSpec, resource: AgentResourceRef): boolean {
  if (resource.kind === "mcp") {
    return spec.mcp_servers.some(
      (ref) => ref.account === "organization" && ref.connection_id === resource.id,
    );
  }
  const ids =
    resource.kind === "skill"
      ? spec.skill_ids
      : resource.kind === "context"
        ? spec.context_ids
        : spec.collection_ids;
  return ids.includes(resource.id);
}
