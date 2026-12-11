export type ArchiveStopKind = "routine" | "watch" | "eval_suite" | "exposure" | "embed" | "task";

/** Why the viewer cannot turn an item on from the card. */
export type ArchiveStopBlock =
  "creator_only" | "owner_at_limit" | "not_permitted" | "task_cancelled";

export interface ArchiveItem {
  kind: ArchiveStopKind;
  id: string;
  name: string;
  /** For a task, the table of the board it is on; null for every other kind. */
  table_id: string | null;
}

/** What archiving an agent would turn off now. */
export interface ArchiveImpact {
  counts: Record<ArchiveStopKind, number>;
  /** Every item except other members' watches, which are only counted. */
  items: ArchiveItem[];
  others_watches: number;
  /** Planned tasks on boards the viewer cannot see: counted, never named. */
  hidden_tasks: number;
  /** Live agents whose current or environment-pinned version delegates to this one; their runs fail while it is archived. */
  delegators: { id: string; name: string }[];
  /** Delegating agents whose configuration the viewer cannot read: counted, never named. */
  hidden_delegators: number;
}

export interface ArchiveStop extends ArchiveItem {
  can_enable: boolean;
  blocked: ArchiveStopBlock | null;
}

export interface ArchiveStopList {
  items: ArchiveStop[];
  total: number;
  /** Other members' watches still off: a watch is its owner's, so it is counted, never named. */
  others_watches: number;
  /** Cancelled tasks on boards the viewer cannot see: counted, never named. */
  hidden_tasks: number;
}

export interface ArchiveStopOutcome {
  kind: ArchiveStopKind;
  id: string;
  enabled: boolean;
  reason: string | null;
}
