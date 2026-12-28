import { apiClient } from "@/lib/api-client";
import type { KnowledgeBase, KnowledgeBaseList } from "@/types";

/**
 * Every base the caller may read, archived ones included.
 *
 * One cache entry for the whole console: a bound base that is archived has to
 * be told apart from one that is gone, so the list keeps it and each picker
 * leaves it out with `notArchived`.
 */
export const listKnowledgeBases = async (): Promise<KnowledgeBase[]> =>
  (await apiClient.get<KnowledgeBaseList>("/kb", { params: { include_archived: "true" } })).items;

/** For a picker: the bases that can be chosen, without the archived ones. */
export const notArchived = (kb: { archived_at?: string | null }): boolean => !kb.archived_at;
