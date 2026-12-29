/**
 * API client for skill changes an agent proposed.
 *
 * The body comes down whole, and that is deliberate: somebody deciding whether an
 * agent's rewrite of a policy becomes the policy has to read it. A listing that
 * carried only a name would make the decision a coin flip with an audit trail.
 */

import type { ReachedAgent } from "@/types/authoring";
import type { ArtifactScan } from "@/types/artifact-scan";
import { apiClient } from "./api-client";

export type ProposalStatus = "pending" | "applied" | "discarded";

export interface SkillChangeRecord {
  id: string;
  /** The skill this edits; null for one the agent wrote from nothing. */
  skill_id: string | null;
  agent_id: string | null;
  /** Where it was written, so the exchange behind it can be read. */
  conversation_id: string | null;
  name: string;
  description: string;
  content: string;
  /** The resource files, as name to content. */
  resources: Record<string, string>;
  /** The proposed text quotes a credential: shown redacted, and Apply and Check refuse it. */
  contains_credential?: boolean;
  /**
   * Attack-pattern findings in a pending change, for its reviewer; null once decided.
   * Read with one change only: the list carries none.
   */
  scan?: ArtifactScan | null;
  status: ProposalStatus;
  decided_by_user_id: string | null;
  decided_at: string | null;
  /** The skill version the proposal was written against; Apply refuses past it. */
  base_version?: number | null;
  /** The fork the change is to; null for the main line. */
  fork_id: string | null;
  /** What wrote it: an agent's workspace, the assistant, or a library update. */
  source?: "workspace" | "improve" | "library" | null;
  /** The authoring assistant's request behind it; null for a change a workspace wrote. */
  authoring_request_id?: string | null;
  rationale?: string;
  /** Run ids and quotes, each checked against its run; no quote without `runs:view`. */
  evidence?: { run_id: string; quote: string | null }[];
  evidence_dropped?: number;
  expected_effect?: string;
  /** Raised each time a new run rewrites the pending proposal; a decision names it. */
  revision: number;
  /** The agents whose served version reads the skill - where applying goes live at once. */
  reaches: ReachedAgent[];
  reaches_hidden: number;
  created_at: string;
  updated_at: string | null;
}

interface SkillChangeList {
  items: SkillChangeRecord[];
  total: number;
}

const ROOT = "/skill-changes";

export async function listSkillChanges(status?: ProposalStatus): Promise<SkillChangeRecord[]> {
  const query = status === undefined ? "" : `?status=${status}`;
  const data = await apiClient.get<SkillChangeList>(`${ROOT}${query}`);
  return data.items;
}

/** One change as its reviewer opens it, with the text in it that matches an attack pattern. */
export async function getSkillChange(id: string): Promise<SkillChangeRecord> {
  return apiClient.get<SkillChangeRecord>(`${ROOT}/${id}`);
}

/** Accept it. The skill is rewritten and every agent bound to it follows the new body. */
export async function applySkillChange(
  change: Pick<SkillChangeRecord, "id" | "revision">,
): Promise<SkillChangeRecord> {
  return apiClient.post<SkillChangeRecord>(`${ROOT}/${change.id}/apply`, {
    revision: change.revision,
  });
}

/** Refuse it, keeping the record of what was proposed. */
export async function discardSkillChange(
  change: Pick<SkillChangeRecord, "id" | "revision">,
): Promise<SkillChangeRecord> {
  return apiClient.post<SkillChangeRecord>(`${ROOT}/${change.id}/discard`, {
    revision: change.revision,
  });
}
