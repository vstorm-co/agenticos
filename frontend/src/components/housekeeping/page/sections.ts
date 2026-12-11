import {
  Cpu,
  FlaskConical,
  KeyRound,
  LockKeyhole,
  MessagesSquare,
  Plug,
  type LucideIcon,
} from "lucide-react";

import {
  AgentIcon,
  KnowledgeIcon,
  RoutineIcon,
  SkillIcon,
  WorkflowIcon,
} from "@/components/icons/product-icons";
import type {
  HousekeepingFinding,
  HousekeepingOwner,
  HousekeepingPlanned,
  HousekeepingResourceType,
  HousekeepingSummaryItem,
} from "@/lib/housekeeping-api";

/** One card of the To review tab when it groups by type. */
export interface Section {
  /** Its name under `housekeeping.page.sections`. */
  key: string;
  /** The first names the list its Open link goes to. */
  types: readonly [HousekeepingResourceType, ...HousekeepingResourceType[]];
  icon: LucideIcon;
}

/** The To review tab's sections, in the order they are told apart when nothing saves money. */
export const SECTIONS: readonly Section[] = [
  { key: "agents", types: ["agent"], icon: AgentIcon },
  { key: "knowledgeBases", types: ["knowledge_base"], icon: KnowledgeIcon },
  { key: "routines", types: ["routine", "watch"], icon: RoutineIcon },
  { key: "workflows", types: ["workflow"], icon: WorkflowIcon },
  { key: "integrations", types: ["mcp_connection"], icon: Plug },
  { key: "skills", types: ["skill", "skill_fork"], icon: SkillIcon },
  { key: "channelBots", types: ["channel_bot"], icon: MessagesSquare },
  { key: "apiKeys", types: ["api_key"], icon: KeyRound },
  { key: "models", types: ["model_profile"], icon: Cpu },
  { key: "evalSuites", types: ["eval_suite"], icon: FlaskConical },
  { key: "vault", types: ["secret"], icon: LockKeyhole },
];

export const SECTION_OF = Object.fromEntries(
  SECTIONS.flatMap((section) => section.types.map((type) => [type, section])),
) as Record<HousekeepingResourceType, Section>;

/** Each type's icon: its section's. */
export const TYPE_ICONS = Object.fromEntries(
  SECTIONS.flatMap((section) => section.types.map((type) => [type, section.icon])),
) as Record<HousekeepingResourceType, LucideIcon>;

/** How many types the rail's bars name before the rest fold into Other. */
export const RAIL_TYPES = 7;

/**
 * The summary's counts and savings per section rather than per type - a routine and a
 * watch are both Routines - keyed by each section's first type, most suggestions first.
 */
export function sectionItems(items: readonly HousekeepingSummaryItem[]): HousekeepingSummaryItem[] {
  const merged = new Map<string, HousekeepingSummaryItem>();
  for (const item of items) {
    const section = SECTION_OF[item.resource_type];
    const type = section.types[0];
    const seen = merged.get(type);
    if (seen === undefined) {
      merged.set(type, { ...item, resource_type: type });
      continue;
    }
    const amounts = [seen.estimated_monthly_usd, item.estimated_monthly_usd].filter(
      (amount): amount is string => amount !== null,
    );
    merged.set(type, {
      ...seen,
      count: seen.count + item.count,
      estimated_monthly_usd:
        amounts.length === 0
          ? null
          : String(amounts.reduce((total, amount) => total + Number(amount), 0)),
      oldest_since: seen.oldest_since < item.oldest_since ? seen.oldest_since : item.oldest_since,
      newest_since: seen.newest_since > item.newest_since ? seen.newest_since : item.newest_since,
    });
  }
  return [...merged.values()].sort((a, b) => b.count - a.count);
}

/** One card of the To review tab: a resource, and every open suggestion about it. */
export interface ResourceRow {
  /** The suggestion the card leads with: the largest saving, then the oldest. */
  primary: HousekeepingFinding;
  /** Its other suggestions, named under the lead one's reason. */
  others: HousekeepingFinding[];
  /** What acting on all of them would save a month, in USD; null when none is priced. */
  saving: string | null;
  /** The soonest pause or revocation housekeeping has planned on it. */
  planned: HousekeepingPlanned | null;
}

/** How soon a planned action counts as falling due, for big wins and `?due=week`. */
const WEEK_MS = 7 * 24 * 60 * 60 * 1000;

/** The value `?type=` holds for the sections the rail folds into Other. */
export const OTHER_SECTIONS = "other";

/** How many cards To review shows before it leads with the biggest wins alone. */
export const BIG_WINS_FROM = 15;

/** The orders To review can sort its cards in; `saving` is the default. */
export const SORTS = ["saving", "waiting", "due"] as const;

export type Sort = (typeof SORTS)[number];

/** A `?sort=` value as one of `SORTS`, or the default for anything else. */
export function parseSort(value: string | null): Sort {
  return (SORTS as readonly string[]).includes(value ?? "") ? (value as Sort) : "saving";
}

function savingOf(finding: HousekeepingFinding): number {
  return Number(finding.estimated_monthly_usd ?? 0);
}

/**
 * One row per resource: its suggestions with the largest saving first, then the
 * oldest, the lead one first; what all of them would save; and the soonest planned
 * action on it.
 */
export function resourceRows(findings: readonly HousekeepingFinding[]): ResourceRow[] {
  const byResource = new Map<string, HousekeepingFinding[]>();
  for (const finding of findings) {
    const key = `${finding.resource_type}:${finding.resource_id}`;
    byResource.set(key, [...(byResource.get(key) ?? []), finding]);
  }
  return [...byResource.values()].map((all) => {
    const [primary, ...others] = [...all].sort(
      (a, b) => savingOf(b) - savingOf(a) || a.first_seen_at.localeCompare(b.first_seen_at),
    ) as [HousekeepingFinding, ...HousekeepingFinding[]];
    const priced = all.filter((finding) => finding.estimated_monthly_usd !== null);
    const planned = all
      .flatMap((finding) => (finding.planned_action ? [finding.planned_action] : []))
      .sort((a, b) => a.due_at.localeCompare(b.due_at));
    return {
      primary,
      others,
      saving:
        priced.length === 0
          ? null
          : String(priced.reduce((total, finding) => total + savingOf(finding), 0)),
      planned: planned[0] ?? null,
    };
  });
}

/** Whether a planned action falls due within the next seven days. */
export function dueThisWeek(row: ResourceRow, now: number = Date.now()): boolean {
  return row.planned !== null && new Date(row.planned.due_at).getTime() - now <= WEEK_MS;
}

/** A row worth leading with: it saves money, or housekeeping acts on it within a week. */
export function isBigWin(row: ResourceRow, now: number = Date.now()): boolean {
  return Number(row.saving ?? 0) > 0 || dueThisWeek(row, now);
}

/** When a row's oldest suggestion was first raised. */
function waitingSince(row: ResourceRow): string {
  return [row.primary, ...row.others]
    .map((finding) => finding.first_seen_at)
    .reduce((oldest, since) => (since < oldest ? since : oldest));
}

/** When a row's planned action falls due, with none after every date. */
function dueAt(row: ResourceRow): number {
  return row.planned === null ? Infinity : new Date(row.planned.due_at).getTime();
}

/** The rows in the order `sort` names, the largest saving breaking ties. */
export function sortRows(rows: readonly ResourceRow[], sort: Sort): ResourceRow[] {
  const saving = (a: ResourceRow, b: ResourceRow) => Number(b.saving ?? 0) - Number(a.saving ?? 0);
  const order: Record<Sort, (a: ResourceRow, b: ResourceRow) => number> = {
    saving: (a, b) => saving(a, b) || waitingSince(a).localeCompare(waitingSince(b)),
    waiting: (a, b) => waitingSince(a).localeCompare(waitingSince(b)) || saving(a, b),
    due: (a, b) => dueAt(a) - dueAt(b) || saving(a, b),
  };
  return [...rows].sort(order[sort]);
}

/**
 * The types a `?type=` value names: a section by its first type, or for `other` the
 * types the rail folds into Other; null for no filter or a value naming nothing.
 */
export function typesOf(
  key: string | null,
  otherTypes: readonly HousekeepingResourceType[],
): readonly HousekeepingResourceType[] | null {
  if (key === OTHER_SECTIONS) return otherTypes;
  return SECTIONS.find((section) => section.types[0] === key)?.types ?? null;
}

/** The section a `?type=` value names, for its title and its list's link. */
export function sectionOf(key: string | null): Section | null {
  return SECTIONS.find((section) => section.types[0] === key) ?? null;
}

/** The Owner filter's key for what the organization owns. */
export const OWNED_BY_ORG = "org";

/** Who a row is owned by, as the Owner filter keys it: a user, or the organization. */
export function ownerKey(row: ResourceRow): string {
  return row.primary.owner?.user_id ?? OWNED_BY_ORG;
}

/** The colours a type's tile is tinted with, from the series a type keeps across the console. */
export type TypeTone = "teal" | "indigo" | "violet" | "amber" | "rose";

const TONES_OF: Readonly<Record<string, TypeTone>> = {
  routines: "teal",
  workflows: "indigo",
  skills: "violet",
  apiKeys: "amber",
  models: "rose",
};

/** Each type's tint, where it has one; the rest, the vault among them, stay neutral. */
export const TYPE_TONES = Object.fromEntries(
  SECTIONS.flatMap((section) =>
    TONES_OF[section.key] ? section.types.map((type) => [type, TONES_OF[section.key]]) : [],
  ),
) as Partial<Record<HousekeepingResourceType, TypeTone>>;

export const GROUP_BYS = ["type", "owner", "rule"] as const;

export type GroupBy = (typeof GROUP_BYS)[number];

/** What a `?group=` value names; anything else groups by type, the default. */
export function parseGroupBy(value: string | null): GroupBy {
  return GROUP_BYS.find((by) => by === value) ?? "type";
}

/** One card of suggestions: a type's section, one owner's, or one rule's. */
export interface Group {
  key: string;
  findings: HousekeepingFinding[];
  /**
   * What acting on all of them would save a month, in USD; 0 when nothing is priced.
   * A resource's suggestions are alternatives, so each counts once, at its largest.
   */
  saving: number;
  /** Set when grouping by type. */
  section?: Section;
  /** Set when grouping by owner; null for what the organization owns. */
  owner?: HousekeepingOwner | null;
  /** Set when grouping by rule. */
  rule?: string;
}

function saving(finding: HousekeepingFinding): number {
  return finding.estimated_monthly_usd === null ? 0 : Number(finding.estimated_monthly_usd);
}

function savingOf(findings: readonly HousekeepingFinding[]): number {
  const largest = new Map<string, number>();
  for (const finding of findings) {
    const resource = `${finding.resource_type}:${finding.resource_id}`;
    largest.set(resource, Math.max(largest.get(resource) ?? 0, saving(finding)));
  }
  return [...largest.values()].reduce((total, value) => total + value, 0);
}

function keyOf(finding: HousekeepingFinding, by: GroupBy): string {
  switch (by) {
    case "type":
      return SECTION_OF[finding.resource_type].key;
    case "owner":
      return finding.owner?.user_id ?? "";
    case "rule":
      return finding.rule;
  }
}

/**
 * The suggestions in cards: the largest saving first inside each card, and the cards
 * by what they would save, largest first. Cards that save nothing come after, by
 * section order when grouped by type and by how many they hold otherwise.
 */
export function groupFindings(findings: readonly HousekeepingFinding[], by: GroupBy): Group[] {
  const groups = new Map<string, Group>();
  for (const finding of findings) {
    const key = keyOf(finding, by);
    let group = groups.get(key);
    if (group === undefined) {
      group = {
        key,
        findings: [],
        saving: 0,
        ...(by === "type" && { section: SECTION_OF[finding.resource_type] }),
        ...(by === "owner" && { owner: finding.owner ?? null }),
        ...(by === "rule" && { rule: finding.rule }),
      };
      groups.set(key, group);
    }
    group.findings.push(finding);
  }
  for (const group of groups.values()) {
    group.saving = savingOf(group.findings);
    group.findings.sort(
      (a, b) => saving(b) - saving(a) || a.first_seen_at.localeCompare(b.first_seen_at),
    );
  }
  const order = (group: Group) =>
    group.section ? SECTIONS.indexOf(group.section) : -group.findings.length;
  return [...groups.values()].sort(
    (a, b) => b.saving - a.saving || order(a) - order(b) || a.key.localeCompare(b.key),
  );
}
