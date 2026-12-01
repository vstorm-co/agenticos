export type ArchiveStopKind = "routine" | "watch" | "eval_suite" | "exposure" | "embed";

/** Why the viewer cannot turn an item on from the card. */
export type ArchiveStopBlock = "creator_only" | "owner_only" | "owner_at_limit" | "not_permitted";

export interface ArchiveItem {
  kind: ArchiveStopKind;
  id: string;
  name: string;
}

/** What archiving an agent would turn off now. */
export interface ArchiveImpact {
  counts: Record<ArchiveStopKind, number>;
  items: ArchiveItem[];
}

export interface ArchiveStop extends ArchiveItem {
  can_enable: boolean;
  blocked: ArchiveStopBlock | null;
}

export interface ArchiveStopOutcome {
  kind: ArchiveStopKind;
  id: string;
  enabled: boolean;
  reason: string | null;
}
