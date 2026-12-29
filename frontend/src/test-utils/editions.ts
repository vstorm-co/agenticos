import type { EditionOverview } from "@/types/editions";

/** What the server answers for a knowledge base whose files nobody has grouped. */
export const NO_EDITIONS: EditionOverview = {
  groups: [],
  groups_total: 0,
  patterns: [],
  waiting: [],
  waiting_total: 0,
};
