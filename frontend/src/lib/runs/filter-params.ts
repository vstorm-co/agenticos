/**
 * How Activity's narrowing travels: as query parameters, in one vocabulary.
 *
 * Every one of these used to be `useState` inside the run history tab, and the
 * cost was not the reload - it was that **no card could hand over to its own
 * rows**. The dashboard says Mattermost 31 and could only ever link to all 58
 * runs, so three of its cards carried no link at all (#768). One module owns
 * both directions now: the page parses the URL into filters, and anything that
 * wants to point at a slice builds the link with {@link runsHref} rather than
 * assembling parameter names of its own.
 *
 * `all` is the absence of a filter, not a value: it is never written to the URL,
 * so a link carries only what it actually narrows and a cleared filter leaves no
 * trace behind in the address bar.
 */

import type { WidgetOptions } from "@/lib/dashboard/layouts";
import { formatPeriodParam, type Period } from "@/lib/dashboard/period";
import { ROUTES } from "@/lib/constants";
import { setUrlParam } from "@/lib/utils";
import { isPlatformWorkKind } from "@/lib/runs/platform-work-kind";
import { ragOperations, type RagOperation } from "@/types/rag-activity";
import type { PlatformWorkKind, RunSource, RunStatus } from "@/types/runs";

/**
 * The statuses a run ends in when it did not do its job: "What went wrong" as
 * one choice in Activity, and what a summary counts as failed.
 */
export const PROBLEM_STATUSES: readonly RunStatus[] = [
  "failed",
  "budget_exceeded",
  "guardrail_blocked",
  "loop_stopped",
];

/** Whether a run ended without doing its job, by the one rule the console has for it. */
export function isProblem(status: string | null | undefined): boolean {
  return PROBLEM_STATUSES.some((problem) => problem === status);
}

export interface RunFilters {
  /** Everything, what agents did, or one kind of model call for retrieval and summaries. */
  type: "all" | "runs" | RagOperation;
  status: RunStatus | "all" | "problems" | "partial" | "attention" | "whole";
  surface: string;
  /**
   * Conversations, the ones a person started themselves, an agent answering evals, a
   * platform agent at work, or platform work.
   */
  source: RunSource | "all";
  /** One kind of platform work. Set only while `source` is `platform_work`. */
  work: PlatformWorkKind | "all";
  rated: "all" | "up" | "down";
  userId: string;
  /** The runs of the people who are in this group today, on Runs and on Spend alike. */
  groupId: string;
  versionId: string;
  /** The model as a run recorded it - the label the dashboard's bars count. */
  model: string;
  /** Text runs or voice calls (#54). */
  modality: "all" | "text" | "voice";
  /** Test runs, of an agent or of a workflow step's cases: only them, none of them, or both. */
  test: "all" | "only" | "hide";
}

export const DEFAULT_RUN_FILTERS: RunFilters = {
  type: "all",
  status: "all",
  surface: "all",
  source: "all",
  work: "all",
  rated: "all",
  userId: "all",
  groupId: "all",
  versionId: "all",
  model: "all",
  modality: "all",
  test: "all",
};

/** The group both Runs and Spend are narrowed to, if any. */
export function chosenGroup({ groupId }: Pick<RunFilters, "groupId">): string | undefined {
  return groupId === DEFAULT_RUN_FILTERS.groupId ? undefined : groupId;
}

/**
 * How many filters are narrowing the list - what a phone's Filters button counts. A kind
 * of platform work has no control behind that button and counts with its source.
 */
export function activeFilterCount(filters: RunFilters): number {
  return (Object.keys(DEFAULT_RUN_FILTERS) as (keyof RunFilters)[]).filter(
    (key) => key !== "work" && filters[key] !== DEFAULT_RUN_FILTERS[key],
  ).length;
}

/** The URL name of each filter. `person` reads better in a pasted link than `userId`. */
const PARAM: Record<keyof RunFilters, string> = {
  type: "type",
  status: "status",
  surface: "surface",
  source: "source",
  work: "work",
  rated: "rated",
  userId: "person",
  groupId: "group",
  versionId: "version",
  model: "model",
  modality: "modality",
  test: "test",
};

const RATINGS = new Set(["up", "down"]);
const MODALITIES = new Set(["text", "voice"]);
const TESTS = new Set(["only", "hide"]);
const SOURCES = new Set(["conversation", "person", "evaluation", "system", "platform_work"]);

/** The kind of model call a type names, or nothing where runs are listed too. */
export function typeOperation(type: RunFilters["type"]): RagOperation | undefined {
  return ragOperations.find((operation) => operation === type);
}

/** Activity's three tabs, in the order the strip draws them. */
export const RUNS_TABS = ["runs", "approvals", "spend"] as const;

export type RunsTab = (typeof RUNS_TABS)[number];

/**
 * Read `?tab=` back, against what the caller may actually open.
 *
 * `approvals` is gated on `approvals:decide`, so a link carrying it that reaches
 * somebody without the permission resolves to the run history rather than to a
 * strip whose selected value has no trigger and no content - which draws as a
 * blank page below the tabs. Anything unrecognised falls back the same way, for
 * the reason {@link parseRunFilters} does: a pasted link naming a tab this build
 * renamed should still open the page.
 */
export function parseRunsTab(param: string | null, canDecide: boolean): RunsTab {
  const tab = RUNS_TABS.find((name) => name === param?.trim()) ?? "runs";
  return tab === "approvals" && !canDecide ? "runs" : tab;
}

/** The ways the Spend tab slices one bill, in the order the switch draws them. */
export const SPEND_FACETS = ["agent", "provider", "key", "person", "platform"] as const;

export type SpendFacet = (typeof SPEND_FACETS)[number];

/** Read `?by=` back; a slice this build does not have opens the tab on its first one. */
export function parseSpendFacet(param: string | null): SpendFacet {
  return SPEND_FACETS.find((name) => name === param?.trim()) ?? "agent";
}

/**
 * Read a URL back into filters, forgivingly.
 *
 * Anything unrecognised falls back to "all" rather than to an error: a pasted
 * link with a status this build renamed should still open the page, narrowed by
 * whatever else it carried. `rated` and `modality` are the closed sets worth checking here -
 * the others are ids and free strings the backend answers for, and a status it
 * does not know is refused by name at the API rather than guessed at here.
 */
export function parseRunFilters(params: URLSearchParams): RunFilters {
  const read = (key: keyof RunFilters) => params.get(PARAM[key])?.trim() || "all";
  const rated = read("rated");
  const modality = read("modality");
  const test = read("test");
  const work = read("work");
  // A kind narrows platform work, whatever source a hand-written link names beside it.
  const source = isPlatformWorkKind(work) ? "platform_work" : read("source");
  // A pasted link may still carry `every`, which named every surface: no filter.
  const surface = read("surface");
  const type = read("type");
  // A call has no status, surface or person, so its kind stands alone.
  const operation = typeOperation(type as RunFilters["type"]);
  if (operation) return { ...DEFAULT_RUN_FILTERS, type: operation };
  return {
    type: type === "runs" ? "runs" : "all",
    status: read("status") as RunFilters["status"],
    surface: surface === "every" ? "all" : surface,
    source: SOURCES.has(source) ? (source as RunSource) : "all",
    work: isPlatformWorkKind(work) ? work : "all",
    rated: RATINGS.has(rated) ? (rated as RunFilters["rated"]) : "all",
    userId: read("userId"),
    groupId: read("groupId"),
    versionId: read("versionId"),
    model: read("model"),
    modality: MODALITIES.has(modality) ? (modality as RunFilters["modality"]) : "all",
    test: TESTS.has(test) ? (test as RunFilters["test"]) : "all",
  };
}

/** Which filters are set, as URL parameters. An `all` contributes nothing. */
export function runFilterParams(filters: Partial<RunFilters>): Record<string, string> {
  const params: Record<string, string> = {};
  for (const [key, value] of Object.entries(filters) as [keyof RunFilters, string][]) {
    if (value && value !== "all") params[PARAM[key]] = value;
  }
  return params;
}

/**
 * Mirror the filters into the address bar - every parameter, set or cleared.
 *
 * Cleared explicitly rather than only written: a filter dropped from the object
 * but left in the URL is one a reload would bring back, which is the shape of
 * bug a person only meets after they thought they had cleared it.
 */
export function writeRunFilters(filters: RunFilters): void {
  const params = runFilterParams(filters);
  for (const name of Object.values(PARAM)) setUrlParam(name, params[name] ?? null);
}

/** Whether anything is narrowed - what the tab says out loud when a list is empty. */
export function isNarrowed(filters: RunFilters): boolean {
  return Object.keys(runFilterParams(filters)).length > 0;
}

/**
 * A link to Activity, narrowed to one slice of one window.
 *
 * The window travels as the preset id where there is one (`period=30d` means "the
 * last 30 days on the day it is clicked", not the dates a card happened to resolve
 * this morning) - the form `parsePeriodParam` reads back. A dashboard card builds
 * its links with {@link cardRunsHref}.
 */
export function runsHref(options: {
  period?: Period;
  filters?: Partial<RunFilters>;
  /** `duration` is the p95 figure's hand-off: the slow runs, slowest first. */
  sort?: "duration";
  agentId?: string;
  /** `hide` leaves out what the agent did for another one, whose own row holds the cost. */
  delegated?: "hide";
  /** Which tab to open on. `runs` is the default and is never written. */
  tab?: RunsTab;
  /** Which slice the Spend tab opens on. `agent` is the default and is never written. */
  by?: SpendFacet;
}): string {
  const params = new URLSearchParams(runFilterParams(options.filters ?? {}));
  if (options.tab && options.tab !== "runs") params.set("tab", options.tab);
  if (options.by && options.by !== "agent") params.set("by", options.by);
  if (options.agentId) params.set("agent", options.agentId);
  if (options.delegated) params.set("delegated", options.delegated);
  if (options.sort) {
    params.set("sort", options.sort);
    // The figure measured runs, so the calls beside them would not be behind it.
    params.set("type", "runs");
  }
  if (options.period) params.set("period", formatPeriodParam(options.period));
  const query = params.toString();
  return query ? `${ROUTES.RUNS}?${query}` : ROUTES.RUNS;
}

/**
 * The runs behind a figure on a dashboard card, or its See all.
 *
 * Every link from a card to Activity is built here, so that it opens the runs the card
 * counted: in its period, of the agent, person or group it is narrowed to, and of the same
 * kind. That is the agents' work, and on a card about a person only what they started
 * themselves; a card that counts something else names its own `source`, or `all`.
 *
 * Spend can be narrowed to a group but not to one agent or person. A card about either
 * opens the slice that has a row for them.
 */
export function cardRunsHref({
  card,
  filters,
  ...link
}: Omit<Parameters<typeof runsHref>[0], "period"> & {
  period: Period;
  /** What the card is narrowed to. */
  card: WidgetOptions | undefined;
}): string {
  const groupId = card?.groupId;
  if (link.tab === "spend") {
    const by = link.by ?? (card?.userId ? "person" : "agent");
    return runsHref({ ...link, by, filters: { groupId } });
  }
  const about: Partial<RunFilters> = card?.userId
    ? { userId: card.userId, source: "person" }
    : { source: filters?.source ?? "conversation" };
  return runsHref({
    ...link,
    agentId: link.agentId ?? card?.agentId,
    filters: { ...filters, ...about, groupId },
  });
}

/**
 * What a status filter asks the API.
 *
 * `problems` is every one of {@link PROBLEM_STATUSES}. `partial` is the completed runs whose
 * answer is only partial and `whole` the ones that are not - a partial answer is a
 * `completed` run on the wire, so neither is a status the API has. `attention` is the
 * problems and the partial answers together.
 */
export function runStatusQuery(status: RunFilters["status"]): {
  statuses?: RunStatus[];
  partial?: boolean;
} {
  if (status === "all") return {};
  if (status === "problems") return { statuses: [...PROBLEM_STATUSES] };
  if (status === "partial") return { partial: true };
  if (status === "attention") return { statuses: [...PROBLEM_STATUSES], partial: true };
  if (status === "whole") return { statuses: ["completed"], partial: false };
  return { statuses: [status] };
}

/**
 * Surfaces that record platform work beside an agent's own runs: a watch's checks, and
 * `proactive`, which an older link may carry for them, channel replies and the rest.
 */
const MIXED_SURFACES = new Set(["watch_check", "proactive"]);

/**
 * Whether the run list holds platform work: what the platform does on its own for
 * people, such as its personal looks, memory upkeep and follow-up suggestions, and a
 * watch's checks that found nothing.
 *
 * Left out until somebody asks for it with `?background=show`, or with a filter that
 * holds it. The `platform_work` source and the `follow_ups` surface hold nothing else, so
 * hiding it there would only empty the list. A mixed surface shows all it has, and there
 * `hide` still takes the platform's part away.
 */
export function showsPlatformWork(
  background: string | null,
  { surface, source }: Pick<RunFilters, "surface" | "source">,
): boolean {
  if (source === "platform_work" || surface === "follow_ups") return true;
  return MIXED_SURFACES.has(surface) ? background !== "hide" : background === "show";
}

/**
 * What `?background=` says for a choice made under these filters.
 *
 * Showing it is written even where the surface shows it anyway, so that the choice still
 * holds once the surface is cleared. Leaving it out is what every other list does unasked.
 */
export function platformWorkParam(
  shown: boolean,
  filters: Pick<RunFilters, "surface" | "source">,
): "show" | "hide" | null {
  if (shown) return "show";
  return showsPlatformWork(null, filters) ? "hide" : null;
}

/**
 * Whether showing platform work or leaving it out changes this list at all. Not on a
 * surface that never records it, nor on the one that records nothing else, nor under a
 * source: each holds all of it or none.
 */
export function offersPlatformWork({ surface, source }: RunFilters): boolean {
  return source === "all" && (surface === "all" || MIXED_SURFACES.has(surface));
}
