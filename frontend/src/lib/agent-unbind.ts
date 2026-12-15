import { apiClient } from "@/lib/api-client";
import { SUBAGENTS_ID } from "@/lib/agent-spec";
import type { AgentDetail, AgentSpec, SkillBindingSpec } from "@/types/agents";

/** What an inline specialist binds, as stored: a draft may hold only some of the fields. */
type SpecialistBindings = {
  collection_ids?: string[];
  skill_ids?: string[];
  skill_bindings?: SkillBindingSpec[];
};
export type WithSpecialists = Partial<Pick<AgentSpec, "capabilities">>;

export function specialistsOf(spec: WithSpecialists): SpecialistBindings[] {
  const binding = spec.capabilities?.find((capability) => capability.id === SUBAGENTS_ID);
  const inline = binding?.config.inline;
  return Array.isArray(inline) ? (inline as SpecialistBindings[]) : [];
}

/**
 * The change that drops a reference from every inline specialist holding it, or
 * nothing when none does; specialists that do not hold it are left as stored.
 */
function unbindFromSpecialists(
  spec: AgentSpec,
  holds: (specialist: SpecialistBindings) => boolean,
  drop: (specialist: SpecialistBindings) => SpecialistBindings,
): Partial<AgentSpec> {
  if (!specialistsOf(spec).some(holds)) return {};
  return {
    capabilities: spec.capabilities.map((binding) =>
      binding.id === SUBAGENTS_ID
        ? {
            ...binding,
            config: {
              ...binding.config,
              inline: specialistsOf(spec).map((specialist) =>
                holds(specialist) ? drop(specialist) : specialist,
              ),
            },
          }
        : binding,
    ),
  };
}

/** A resource an agent's spec binds: what housekeeping names when it is archived. */
export interface BoundResource {
  type: "skill" | "knowledge_base" | "mcp_connection";
  id: string;
}

/**
 * The change to a spec that takes one resource out of it: from the agent itself and
 * from every inline specialist holding it. An organization MCP server is bound at
 * the top level only.
 */
export function withoutArchived(spec: AgentSpec, resource: BoundResource): Partial<AgentSpec> {
  const { id } = resource;
  if (resource.type === "mcp_connection") {
    return {
      mcp_servers: spec.mcp_servers.filter(
        (ref) => ref.account !== "organization" || ref.connection_id !== id,
      ),
    };
  }
  if (resource.type === "knowledge_base") {
    return {
      collection_ids: spec.collection_ids.filter((bound) => bound !== id),
      ...unbindFromSpecialists(
        spec,
        (specialist) => (specialist.collection_ids ?? []).includes(id),
        (specialist) => ({
          ...specialist,
          collection_ids: (specialist.collection_ids ?? []).filter((bound) => bound !== id),
        }),
      ),
    };
  }
  return {
    skill_ids: spec.skill_ids.filter((bound) => bound !== id),
    skill_bindings: (spec.skill_bindings ?? []).filter((binding) => binding.skill_id !== id),
    ...unbindFromSpecialists(
      spec,
      (specialist) =>
        (specialist.skill_ids ?? []).includes(id) ||
        (specialist.skill_bindings ?? []).some((binding) => binding.skill_id === id),
      (specialist) => ({
        ...specialist,
        skill_ids: (specialist.skill_ids ?? []).filter((bound) => bound !== id),
        ...(specialist.skill_bindings
          ? {
              skill_bindings: specialist.skill_bindings.filter(
                (binding) => binding.skill_id !== id,
              ),
            }
          : {}),
      }),
    ),
  };
}

/**
 * Take one resource out of an agent's draft, against the draft as it is now; the
 * published version keeps it until the next publish.
 */
export async function removeFromDraft(agentId: string, resource: BoundResource): Promise<void> {
  const agent = await apiClient.get<AgentDetail>(`/agents/${agentId}`);
  await apiClient.put<AgentDetail>(`/agents/${agentId}/draft`, {
    spec: { ...agent.draft_spec, ...withoutArchived(agent.draft_spec, resource) },
    expected_revision: agent.draft_revision,
  });
}
