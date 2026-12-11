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

const SECTION_OF = Object.fromEntries(
  SECTIONS.flatMap((section) => section.types.map((type) => [type, section])),
) as Record<HousekeepingResourceType, Section>;

/** Each type's icon: its section's. */
export const TYPE_ICONS = Object.fromEntries(
  SECTIONS.flatMap((section) => section.types.map((type) => [type, section.icon])),
) as Record<HousekeepingResourceType, LucideIcon>;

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
