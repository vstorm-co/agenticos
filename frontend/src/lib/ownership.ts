/**
 * Handing an agent, workflow, knowledge base, skill, dataset, routine or eval suite to
 * another member. The server decides who may and who may receive it; this module says
 * where each kind's owner route is and which members are worth offering.
 */

import { apiClient } from "@/lib/api-client";
import type { OrganizationMember } from "@/types/organization";
import type { Permission, RoleCatalog } from "@/types/permissions";

/** The kinds the generic sharing routes hand over, by their sharing key. */
export type ShareableOwnedKind = "agent" | "workflow" | "collection" | "skill" | "dataset";

/** One thing whose owner can change, addressed the way its route needs. */
export type OwnerTarget =
  | { kind: ShareableOwnedKind; id: string }
  | { kind: "routine" | "eval_suite"; agentId: string; id: string };

export type OwnedKind = OwnerTarget["kind"];

/** What the generic route answers; a routine or suite answers with its own row. */
export interface OwnerTransferResult {
  owner_user_id: string;
  previous_owner_user_id: string | null;
  kept_previous_owner: boolean;
}

const ROOT: Record<ShareableOwnedKind, string> = {
  agent: "/agents",
  workflow: "/workflows",
  collection: "/kb",
  skill: "/skills",
  dataset: "/datasets",
};

/**
 * The permission a recipient's role must hold, at any scope, to own one: what it takes
 * to manage it, or for a routine to run its agent.
 */
const RECEIVES: Record<OwnedKind, Permission> = {
  agent: "agents:edit",
  workflow: "workflows:edit",
  collection: "collections:edit",
  skill: "skills:edit",
  dataset: "datasets:edit",
  routine: "agents:run",
  eval_suite: "agents:edit",
};

/** The caller's own permission that lets them hand over anybody's, at scope `all`. */
export const HANDS_OVER_ANY: Record<OwnedKind, Permission> = {
  agent: "agents:edit",
  workflow: "workflows:edit",
  collection: "collections:edit",
  skill: "skills:edit",
  dataset: "datasets:edit",
  routine: "agents:edit",
  eval_suite: "agents:edit",
};

const SHAREABLE: readonly string[] = Object.keys(ROOT);

export const isShareableOwnedKind = (kind: string): kind is ShareableOwnedKind =>
  SHAREABLE.includes(kind);

/** Whether a kind leaves its previous owner an edit grant: only the shareable ones have grants. */
export const keepsPreviousOwner = (kind: OwnedKind): kind is ShareableOwnedKind =>
  kind !== "routine" && kind !== "eval_suite";

export function transferOwner(
  target: OwnerTarget,
  userId: string,
  keepPreviousOwner: boolean,
): Promise<unknown> {
  if (target.kind === "routine")
    return apiClient.put(`/agents/${target.agentId}/triggers/${target.id}/owner`, {
      user_id: userId,
    });
  if (target.kind === "eval_suite")
    return apiClient.put(`/agents/${target.agentId}/eval-suites/${target.id}/owner`, {
      user_id: userId,
    });
  return apiClient.put<OwnerTransferResult>(`${ROOT[target.kind]}/${target.id}/owner`, {
    user_id: userId,
    keep_previous_owner: keepPreviousOwner,
  });
}

/**
 * The members worth offering: not the current owner, nor anyone the caller excludes,
 * and only those whose role can hold this kind. A role the catalog does not list (or a
 * catalog not loaded yet) is offered, and the server decides.
 */
export function recipients(
  members: readonly OrganizationMember[],
  kind: OwnedKind,
  {
    ownerId,
    catalog,
    exclude = [],
  }: { ownerId: string | null; catalog: RoleCatalog | undefined; exclude?: readonly string[] },
): OrganizationMember[] {
  const needed = RECEIVES[kind];
  const holds = (role: string) => {
    const definition = catalog?.roles.find((entry) => entry.name === role);
    return (
      definition === undefined ||
      definition.permissions.some((entry) => entry.permission === needed && entry.scope !== "none")
    );
  };
  return members.filter(
    (member) =>
      member.user_id !== ownerId && !exclude.includes(member.user_id) && holds(member.role),
  );
}
