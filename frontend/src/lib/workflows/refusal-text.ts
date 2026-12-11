import type { WorkflowGraph } from "./types";

const NODE_FIELD = /^nodes\.([0-9a-f-]{36})(?:\.|$)/;

/**
 * A refused field as a person reads it: the step's name for a `nodes.<id>…`
 * field, the field itself for anything else, and only the message when the step
 * is not in `graph`. `stepName` names a step the way the editor does.
 */
export function refusalText(
  problem: { field: string; message: string },
  graph: WorkflowGraph | null | undefined,
  stepName: (definitionId: string) => string,
): string {
  const match = NODE_FIELD.exec(problem.field);
  if (match === null) return `${problem.field}: ${problem.message}`;
  const node = graph?.nodes.find((candidate) => candidate.id === match[1]);
  if (node === undefined) return problem.message;
  return `${node.label ?? stepName(node.definition_id)}: ${problem.message}`;
}
