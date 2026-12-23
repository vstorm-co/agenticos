/** Files that are editions of one document - "versions" in the console. */

export type EditionNote =
  "title_differs" | "shares_place" | "not_indexed" | "size_differs" | "leaves_group";

export type EditionOrder = "letters" | "numbers" | "dates";

/** One way the files of a knowledge base are named, so that they can be grouped by it. */
export interface EditionPattern {
  /** A regular expression names its groups `name`, `number` and `version`. */
  kind: "simple" | "regex";
  template: string;
  order: EditionOrder;
  /** Group new files that fit as they are indexed. */
  automatic: boolean;
}

/** One file, and whether a normal search reads it now and once a change is saved. */
export interface EditionFile {
  document_id: string;
  filename: string;
  label: string | null;
  position: number | null;
  /** It says what another file of the same version says, so only that one is searched. */
  is_duplicate: boolean;
  added_at: string;
  chunk_count: number;
  /** Whether it has searchable text. */
  indexed: boolean;
  decided_by: "person" | "pattern" | null;
  searched_now: boolean;
  searched_after: boolean;
  notes: EditionNote[];
}

/** A document and its files, oldest first. No id: it does not exist yet. */
export interface EditionGroup {
  id: string | null;
  name: string;
  files: EditionFile[];
}

export interface EditionOverview {
  groups: EditionGroup[];
  groups_total: number;
  /** In the order they are asked: the first one a file fits decides. */
  patterns: EditionPattern[];
  /** Indexed files in no document that nobody has decided about. */
  waiting: EditionFile[];
  waiting_total: number;
}

export interface GroupingPreview {
  /** What lets exactly this change be saved, for 30 minutes. */
  preview_token: string;
  groups: EditionGroup[];
  unmatched: EditionFile[];
  totals: {
    documents: number;
    files: number;
    leaving_search: number;
    returning_to_search: number;
    unmatched: number;
  };
}

export interface GroupingChange {
  groups: {
    id: string | null;
    name: string;
    files: { document_id: string; label: string; position: number; is_duplicate: boolean }[];
  }[];
  delete?: string[];
  not_editions: string[];
  /** Sent only to set the patterns, all of them. */
  patterns?: EditionPattern[];
}
