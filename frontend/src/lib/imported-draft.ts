import { apiClient } from "@/lib/api-client";
import { getWorkflow, updateWorkflowDraft } from "@/lib/workflows/workflows-api";
import type { WorkflowDraftUpdate } from "@/lib/workflows/types";
import type { AgentDetail, AgentDraftUpdate } from "@/types/agents";

export type DraftKind = "agent" | "workflow";

type DraftReview = {
  source: string;
  destination: string;
  id: string;
} & (
  { kind: "workflow"; update: WorkflowDraftUpdate } | { kind: "agent"; update: AgentDraftUpdate }
);

/** Read the remapped copy, never a spec or graph supplied by the archive. */
export async function reviewImportedDraft(
  kind: DraftKind,
  sourceId: string,
  destinationId: string,
): Promise<DraftReview | null> {
  if (sourceId === destinationId) return null;
  if (kind === "workflow") {
    const [copy, target] = await Promise.all([getWorkflow(sourceId), getWorkflow(destinationId)]);
    if (
      !copy.can_edit ||
      copy.visibility !== "private" ||
      copy.current_version_id ||
      !copy.draft_graph?.nodes.length ||
      !target.can_edit
    )
      return null;
    return {
      kind,
      source: copy.name,
      destination: target.name,
      id: target.id,
      update: { graph: copy.draft_graph, expected_revision: target.draft_revision },
    };
  }
  const [copy, target] = await Promise.all([
    apiClient.get<AgentDetail>(`/agents/${sourceId}`),
    apiClient.get<AgentDetail>(`/agents/${destinationId}`),
  ]);
  if (
    !copy.can_edit ||
    copy.visibility !== "private" ||
    copy.current_version_id ||
    !target.can_edit ||
    [copy, target].some((row) => row.kind !== "agent" || row.workflow_id || row.system_key)
  )
    return null;
  return {
    kind,
    source: copy.name,
    destination: target.name,
    id: target.id,
    update: {
      spec: { ...copy.draft_spec, name: target.name, description: target.description },
      expected_revision: target.draft_revision,
    },
  };
}

/** A concurrent edit must fail the write and send the user back to review. */
export async function replaceDraft(review: DraftReview): Promise<void> {
  if (review.kind === "workflow") {
    await updateWorkflowDraft(review.id, review.update);
  } else {
    await apiClient.put<AgentDetail>(`/agents/${review.id}/draft`, review.update);
  }
}
