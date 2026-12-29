/**
 * Who sees which sections, in what order, at what widths.
 *
 * A layout is data: an ordered list of sections, each an ordered list of
 * `{widget, span}` entries.
 *
 * The layout only proposes; the registry's gates dispose. The page filters
 * every entry through its widget's gate, and a section whose entries all fail
 * renders nothing - not even its heading.
 */

import type { Permission } from "@/types/permissions";
import type { PeriodPreset } from "./period";
import { WIDGETS, type CardWidth, type Span, type WidgetId } from "./registry";

/**
 * What one card overrides about itself, against a page that decides for all of
 * them.
 *
 * Absent on nearly every placement, and that is the default worth protecting: a
 * dashboard whose cards each answer about a different window is a dashboard
 * nobody can read across. These exist for the card that genuinely asks a
 * different question - the ninety-day trend beside the month's totals, the one
 * agent under review - and the card says so in its own header when it does.
 *
 * Which of these a widget accepts is its `options` in the registry; anything it
 * does not declare is dropped on read, so a knob that was removed from a widget
 * stops being sent to the API rather than lingering invisibly in a saved row.
 */
export interface WidgetOptions {
  /** Its own window, instead of the page's filter. */
  period?: PeriodPreset;
  /** Which presentation to draw in - one of the widget's declared styles. */
  style?: string;
  /** Narrow every number on this card to one agent. */
  agentId?: string;
  /** Narrow every number on this card to one person. */
  userId?: string;
  /**
   * Narrow every number on this card to one group's members. Never stored: the
   * page's group view sets it on every card it renders, after the saved
   * options are sanitized, so no widget declares it.
   */
  groupId?: string;
}

export interface LayoutEntry {
  /**
   * The entry kind, discriminating this widget placement from a
   * {@link DividerEntry}. Optional and defaulting to `"widget"` so the
   * defaults below — and every arrangement saved before dividers existed — read
   * as widgets without carrying the tag.
   */
  kind?: "widget";
  widget: WidgetId;
  span: CardWidth;
  /** What this card overrides about itself. Absent = it follows the page. */
  options?: WidgetOptions;
}

/**
 * A section divider: a heading a person drops into their own arrangement to
 * break it into named parts. It is not a widget - it exposes no data and has no
 * gate - so it carries only a free-text label and a `collapsed` flag folding
 * the section down to its heading, never a registry id.
 */
export interface DividerEntry {
  kind: "section";
  /** The free-text caption the person typed; may be empty. */
  label: string;
  /** Folded to just the heading on the page; the cards are hidden until reopened. */
  collapsed?: boolean;
}

/** One item in an arrangement: a widget placement or a section divider. */
export type LayoutItem = LayoutEntry | DividerEntry;

/** Narrow a {@link LayoutItem} to a section divider. */
export function isDivider(item: LayoutItem): item is DividerEntry {
  return item.kind === "section";
}

/** Narrow a {@link LayoutItem} to a widget placement. */
export function isWidget(item: LayoutItem): item is LayoutEntry {
  return item.kind !== "section";
}

export interface SectionDef {
  id: string;
  /** The heading a person typed on their own divider. The shipped views have none. */
  title?: string;
  /** Whether this section is folded to its heading — a custom divider's flag. */
  collapsed?: boolean;
  entries: LayoutEntry[];
}

/**
 * Width to grid class. Literal strings so Tailwind's scanner sees them; below
 * `lg` everything stacks full-width. There is deliberately no width-to-pixels
 * table anywhere - charts measure themselves.
 */
export const SPAN_CLASS: Record<CardWidth, string> = {
  s4: "lg:col-span-4",
  s6: "lg:col-span-6",
  s8: "lg:col-span-8",
  s12: "lg:col-span-12",
};

/**
 * The grid every arrangement renders in - the shipped default, a person's own,
 * and the editor between them. A row is as tall as its tallest card, so no card
 * carries a height of its own.
 */
export const ARRANGED_GRID_CLASS = "grid grid-cols-1 gap-4 lg:grid-cols-12 lg:grid-flow-row-dense";

/** The columns a width occupies, out of twelve — `s6` → 6. */
export function spanCols(span: CardWidth): number {
  return Number(span.slice(1));
}

/** Widths in ascending order, for the menu and for snapping a resize. */
export const SPAN_ORDER: CardWidth[] = ["s4", "s6", "s8", "s12"];

/** The allowed width closest to a column count — for snapping a pointer resize. */
export function nearestSpan(columns: number): CardWidth {
  return SPAN_ORDER.reduce((best, span) =>
    Math.abs(spanCols(span) - columns) < Math.abs(spanCols(best) - columns) ? span : best,
  );
}

/**
 * The width a saved placement is drawn at. Arrangements saved before the grid
 * of thirds pair 7 with 5 and 3 with 9, so 5 narrows and 7 widens: a row that
 * filled twelve columns still does.
 */
const DRAWN_AT: Record<Span, CardWidth> = {
  s3: "s4",
  s4: "s4",
  s5: "s4",
  s6: "s6",
  s7: "s8",
  s8: "s8",
  s12: "s12",
};

/** The drawn width of a stored one, or null for a width no release ever wrote. */
export function drawnWidth(span: string | undefined): CardWidth | null {
  return DRAWN_AT[span as Span] ?? null;
}

/** One untitled run of cards, which is what every shipped view is. */
function cards(id: string, entries: LayoutEntry[]): SectionDef[] {
  return [{ id, entries }];
}

/**
 * The organization view's arrangement, whatever the reader's role.
 *
 * One list rather than one per role: the layout only *proposes*, and
 * `visibleSections` below disposes. It shows the cards that answer with data;
 * the catalog holds the rest, each one click away in Customize.
 */
const DEFAULT_SECTIONS = cards("overview", [
  { widget: "summary", span: "s8" },
  { widget: "needs-attention", span: "s4" },
  { widget: "agents", span: "s4" },
  { widget: "top-people", span: "s4" },
  { widget: "spend", span: "s4" },
  { widget: "activity-rhythm", span: "s8" },
  { widget: "surfaces", span: "s4" },
  { widget: "artifacts", span: "s6" },
  { widget: "tables", span: "s6" },
]);

/**
 * A person's own page: what waits for their answer beside today, then what they
 * last used and what it cost. The view everybody opens on.
 */
const ME_SECTIONS = cards("workspace", [
  { widget: "my-waiting", span: "s8" },
  { widget: "my-day", span: "s4" },
  { widget: "my-work", span: "s4" },
  { widget: "conversations", span: "s4" },
  { widget: "my-top-agents", span: "s4" },
  { widget: "artifacts", span: "s4" },
  { widget: "tables", span: "s4" },
  { widget: "my-summary", span: "s4" },
]);

/** One group's members, in the cards that can be narrowed to them. */
const GROUP_SECTIONS = cards("overview", [
  { widget: "summary", span: "s8" },
  { widget: "outcomes", span: "s4" },
  { widget: "agents", span: "s4" },
  { widget: "top-people", span: "s4" },
  { widget: "spend", span: "s4" },
  { widget: "activity-rhythm", span: "s8" },
  { widget: "surfaces", span: "s4" },
]);

/** The host itself, for a deployment admin: every organization at once. */
const DEPLOYMENT_SECTIONS = cards("deployment", [
  { widget: "background-jobs", span: "s8" },
  { widget: "health", span: "s4" },
  { widget: "top-orgs", span: "s8" },
  { widget: "platform", span: "s4" },
]);

/**
 * What comes first on a phone, where the cards stack: what a person can act on
 * before the chart beside it.
 */
export const PHONE_FIRST: Partial<Record<DashboardView, WidgetId>> = {
  org: "needs-attention",
  deployment: "health",
};

/**
 * What a group's view may hold: only the cards that narrow to it - every one
 * reads `/stats/usage`, which takes a `group_id`. Any other would show the
 * whole organization's numbers under the group's name.
 */
export const GROUP_WIDGETS: ReadonlySet<WidgetId> = new Set<WidgetId>([
  "summary",
  "runs",
  "outcomes",
  "agents",
  "top-people",
  "spend",
  "activity-rhythm",
  "surfaces",
  "model-mix",
  "latency",
]);

/**
 * Which dashboard is on screen. A person arranges each on its own; until they
 * do, it is the cards that answer that view's question.
 */
export type DashboardView = "me" | "org" | "group" | "deployment";

export const DASHBOARD_VIEWS: readonly DashboardView[] = ["me", "org", "group", "deployment"];

/** What a view shows until the person arranges it. The gates below are all that differs by role. */
export const DEFAULT_LAYOUTS: Record<DashboardView, SectionDef[]> = {
  me: ME_SECTIONS,
  org: DEFAULT_SECTIONS,
  group: GROUP_SECTIONS,
  deployment: DEPLOYMENT_SECTIONS,
};

/**
 * A section list with every entry the caller may not see removed, and every
 * section that ended up empty dropped - heading included. This is the whole of
 * the page's authorization, and it runs **last**, on whatever layout it is
 * handed: the view's default, or a person's own saved arrangement. A stored
 * preference can reorder or hide, but the gate here is what stops it revealing -
 * a widget that fails its gate is never mounted, so its queries are never
 * issued either, whichever layer put it in the list.
 */
export function visibleSections(
  sections: SectionDef[],
  can: (permission: Permission) => boolean,
  isAppAdmin: boolean,
): SectionDef[] {
  return sections
    .map((section) => ({
      ...section,
      entries: section.entries.filter((entry) => WIDGETS[entry.widget].gate(can, isAppAdmin)),
    }))
    .filter((section) => section.entries.length > 0);
}
