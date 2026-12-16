import {
  Cpu,
  FlaskConical,
  KeyRound,
  LockKeyhole,
  MessagesSquare,
  Plug,
  UserRound,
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
  HousekeepingPlanned,
  HousekeepingResourceType,
  HousekeepingSummaryItem,
} from "@/lib/housekeeping-api";
import { sumOfCents } from "@/lib/money";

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
  { key: "people", types: ["member"], icon: UserRound },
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
/**
 * What types save between them in the reporting currency, as the sum of the amounts
 * shown for each; null when none names one.
 */
export function reportedTotal(
  items: readonly Pick<HousekeepingSummaryItem, "estimated_monthly_reported">[],
): string | null {
  const amounts = items.flatMap((item) =>
    item.estimated_monthly_reported === null ? [] : [item.estimated_monthly_reported],
  );
  return amounts.length === 0 ? null : sumOfCents(amounts);
}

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
      estimated_monthly_usd: amounts.length === 0 ? null : sumOfCents(amounts),
      estimated_monthly_reported: reportedTotal([seen, item]),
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
  /** The largest saving among them a month, in USD, as the summary counts it; null when none is priced. */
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
 * oldest, the lead one first; the largest of their savings, since they are
 * alternatives and their savings do not add up; and the soonest planned action on it.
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
    const largest = priced.reduce<HousekeepingFinding | null>(
      (best, finding) => (best === null || savingOf(finding) > savingOf(best) ? finding : best),
      null,
    );
    const planned = all
      .flatMap((finding) => (finding.planned_action ? [finding.planned_action] : []))
      .sort((a, b) => a.due_at.localeCompare(b.due_at));
    return {
      primary,
      others,
      saving: largest?.estimated_monthly_usd ?? null,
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
