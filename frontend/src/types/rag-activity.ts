import type { AgentRun } from "@/types/runs";

export const ragOperations = [
  "embedding",
  "search_embedding",
  "image_description",
  "vision",
  "embedding_probe",
  "query_expansion",
  "query_filters",
  "topic_embedding",
  "context_summary",
] as const;

export type RagOperation = (typeof ragOperations)[number];

export interface RagCall {
  id: string;
  document_name: string | null;
  document_id: string | null;
  knowledge_base_id: string | null;
  run_id: string | null;
  started_at: string;
  duration_ms: number;
  operation: RagOperation;
  provider: string;
  model: string;
  input_count: number;
  input_tokens: number | null;
  output_tokens: number | null;
  cost_usd: string | null;
  error: string | null;
  truncated: boolean;
}

/** A row of Activity: something an agent did, or a model call that served one. */
export type ActivityRow = AgentRun | RagCall;

/** `GET /runs/feed` names each row's kind; the table reads the row itself. */
export type ActivityItem = { kind: "run"; run: AgentRun } | { kind: "call"; call: RagCall };

/** Whether a row is a model call rather than a run - only a call has an operation. */
export function isRagCall(row: ActivityRow): row is RagCall {
  return "operation" in row;
}

export interface RagDetail extends RagCall {
  request: unknown;
  response: unknown;
}
