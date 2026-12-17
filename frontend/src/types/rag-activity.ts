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

export interface RagDetail extends RagCall {
  request: unknown;
  response: unknown;
}
