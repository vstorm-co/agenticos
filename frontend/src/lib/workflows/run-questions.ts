export const WORKFLOW_QUESTION_ANCHOR_PREFIX = "workflow-question-";

/** Stable anchor for the answer form belonging to one workflow step execution. */
export function workflowQuestionAnchor(nodeRunId: string): string {
  return `${WORKFLOW_QUESTION_ANCHOR_PREFIX}${nodeRunId}`;
}
