/**
 * The personalization layer: a person's own arrangement over the
 * default the view opens on.
 *
 *   effective layout = stored preference ?? view default
 *   visible          = visibleSections(effective, can, isAppAdmin)   // gate last
 *
 * Everything here is the *effective* half - turning a stored preference into a
 * section list, and the transforms that build one. The gate is not here: it is
 * `visibleSections` in `layouts.ts`, run last on whatever this produces, which
 * is what stops a preference ever revealing a widget the caller may not see. A
 * preference can only reorder or hide.
 *
 * An arrangement is a flat list of items, each a widget placement or a section
 * divider. Two groupings sit over that flat list, and both live here so they
 * cannot drift: `sectionsFromItems` is the page's read (grouped into `SectionDef`
 * for rendering), and `groupItems`/`ungroupItems` is the editor's, which keeps
 * the divider object itself so its label and collapse are editable. A
 * section is the divider plus the cards up to the next divider; cards before
 * the first divider are a headingless leading section.
 *
 * Nothing about a stored preference is trusted on read. A widget id retired
 * since it was saved is dropped rather than rendered as a blank card, a width
 * the grid no longer draws becomes the nearest it does - all in `sanitizeEntries`,
 * before the layout is ever built.
 */

import {
  drawnWidth,
  isDivider,
  type DividerEntry,
  type LayoutEntry,
  type LayoutItem,
  type SectionDef,
  type WidgetOptions,
} from "./layouts";
import { PERIOD_PRESETS, type PeriodPreset } from "./period";
import { WIDGETS, WIDGET_IDS, type WidgetDef, type WidgetId } from "./registry";
import type { Permission } from "@/types/permissions";

/**
 * A card's own settings on the wire, snake_cased like the rest of the API.
 * Every field optional and unvalidated: this is what a previous release wrote.
 */
export interface StoredOptions {
  period?: string | null;
  style?: string | null;
  agent_id?: string | null;
  user_id?: string | null;
}

/** A placement as it comes back from the API - permissive, possibly stale. */
export interface StoredEntry {
  /** `"section"` for a divider; absent or `"widget"` for a widget placement. */
  kind?: "widget" | "section";
  widget?: string;
  span?: string;
  /** A divider's caption. */
  label?: string;
  /** Whether a divider's section is folded to its heading. */
  collapsed?: boolean;
  /** A card's own window, style and narrowing. */
  options?: StoredOptions | null;
}

/** The id of the leading (pre-first-divider) section a saved arrangement renders as. */
export const CUSTOM_SECTION_ID = "custom";

const VALID_PERIODS = new Set<string>(PERIOD_PRESETS);

/**
 * Turn stored entries into layout items the editor and page can use, dropping
 * what no longer makes sense and filling in what a person's grid needs:
 *
 * - an entry tagged `"section"` becomes a divider, its label trimmed to length
 *   and its collapse carried through;
 * - an unknown (renamed or retired) widget id is left out entirely;
 * - a width from before the grid of thirds is drawn at the nearest of the four,
 *   and one no release ever wrote falls back to the widget's own.
 *
 * Heights and section colours an older release stored are ignored: a row is as
 * tall as its tallest card, and a section is its heading.
 */
export function sanitizeEntries(stored: StoredEntry[]): LayoutItem[] {
  const items: LayoutItem[] = [];
  for (const entry of stored) {
    if (entry.kind === "section") {
      const divider: DividerEntry = { kind: "section", label: (entry.label ?? "").slice(0, 60) };
      if (entry.collapsed) divider.collapsed = true;
      items.push(divider);
      continue;
    }
    const def = WIDGETS[entry.widget as WidgetId];
    if (!def) continue;
    const span = drawnWidth(entry.span) ?? def.defaultSpan;
    const options = sanitizeOptions(def, entry.options);
    items.push(options ? { widget: def.id, span, options } : { widget: def.id, span });
  }
  return items;
}

/**
 * A stored card's own settings, keeping only what the widget still offers.
 *
 * Read the way every stored field is read here - forgivingly, and against
 * today's registry rather than the one that wrote the row. A window preset this
 * build no longer has, or an agent filter on a widget that has since stopped
 * offering one, is dropped: an option nothing can honour would otherwise be
 * sent back to the API on the next save and narrow a request nobody asked to
 * narrow. An empty result is `undefined`, so a card with nothing to override
 * carries no `options` key at all.
 */
export function sanitizeOptions(
  def: WidgetDef,
  stored: StoredOptions | null | undefined,
): WidgetOptions | undefined {
  if (!stored) return undefined;
  const spec = def.options ?? {};
  const options: WidgetOptions = {};
  if (spec.period && stored.period && VALID_PERIODS.has(stored.period)) {
    options.period = stored.period as PeriodPreset;
  }
  // The style is kept as stored and resolved at render (`resolveStyle`), which
  // is where a widget's own list lives; a style it does not offer draws as its
  // default rather than disappearing from a card that has to render something.
  if (spec.styles && stored.style) options.style = stored.style;
  if (spec.agent && stored.agent_id) options.agentId = stored.agent_id;
  if (spec.person && stored.user_id) options.userId = stored.user_id;
  return Object.keys(options).length > 0 ? options : undefined;
}

/** A shipped view as the editor's starting list: its cards, in order, under no heading. */
export function flattenDefaultToItems(sections: SectionDef[]): LayoutItem[] {
  return sections.flatMap((section) =>
    section.entries.map(({ widget, span }) => ({ widget, span })),
  );
}

/**
 * Group a flat arrangement into sections at its dividers, for the page: cards
 * before the first divider form an untitled leading section, and each divider
 * opens a new one carrying its label and collapse. A section that ends
 * up empty — a divider with no cards under it, or one whose cards were all gated
 * out — is dropped heading and all, the rule `visibleSections` applies to the
 * defaults.
 */
export function sectionsFromItems(items: LayoutItem[]): SectionDef[] {
  const sections: SectionDef[] = [];
  let current: SectionDef = { id: CUSTOM_SECTION_ID, entries: [] };
  let dividerCount = 0;
  const flush = () => {
    if (current.entries.length > 0) sections.push(current);
  };
  for (const item of items) {
    if (isDivider(item)) {
      flush();
      dividerCount += 1;
      current = {
        id: `${CUSTOM_SECTION_ID}-${dividerCount}`,
        title: item.label,
        collapsed: item.collapsed,
        entries: [],
      };
    } else {
      current.entries.push(item);
    }
  }
  flush();
  return sections;
}

/** A section as the editor works on it: the divider itself (or none for the
 * leading group) and the cards beneath it, so both are directly editable. */
export interface ItemSection {
  divider: DividerEntry | null;
  widgets: LayoutEntry[];
}

/**
 * Group a flat item list into editor sections, keeping the divider object so
 * its label and collapse can be edited in place. The leading section
 * (cards before the first divider) is kept only when it holds cards, so it
 * never shows as an empty headingless band.
 */
export function groupItems(items: LayoutItem[]): ItemSection[] {
  const leading: ItemSection = { divider: null, widgets: [] };
  const sections: ItemSection[] = [];
  let current: ItemSection | null = null;
  for (const item of items) {
    if (isDivider(item)) {
      current = { divider: item, widgets: [] };
      sections.push(current);
    } else if (current) {
      current.widgets.push(item);
    } else {
      leading.widgets.push(item);
    }
  }
  return leading.widgets.length > 0 ? [leading, ...sections] : sections;
}

/**
 * Flatten editor sections back to a flat item list: a headingless leading
 * section contributes its cards bare, and every other section its divider
 * followed by its cards. An empty divider section is kept, so an in-progress
 * section a person has made but not filled survives a save (the page drops it
 * on read, exactly as it drops an empty default one).
 */
export function ungroupItems(sections: ItemSection[]): LayoutItem[] {
  const items: LayoutItem[] = [];
  for (const section of sections) {
    if (section.divider) items.push(section.divider);
    items.push(...section.widgets);
  }
  return items;
}

/**
 * Gate a flat item list for the editor: a widget the caller may no longer see
 * is dropped, every divider is kept. The page gates through `visibleSections`
 * instead; this is the editor's equivalent, because the editor works on the
 * flat list and must keep the dividers a person is arranging.
 */
export function visibleItems(
  items: LayoutItem[],
  can: (permission: Permission) => boolean,
  isAppAdmin: boolean,
): LayoutItem[] {
  return items.filter((item) => isDivider(item) || WIDGETS[item.widget].gate(can, isAppAdmin));
}

/**
 * The widgets a person may add, gated. The catalog is a second surface with the
 * same secrets as the page, so it passes through the same gate - a widget the
 * caller cannot see must not be offered, or the list leaks what the page hides.
 */
export function widgetCatalog(
  can: (permission: Permission) => boolean,
  isAppAdmin: boolean,
): WidgetDef[] {
  return WIDGET_IDS.map((id) => WIDGETS[id]).filter((def) => def.gate(can, isAppAdmin));
}

/** A fresh placement at the widget's own width. */
export function newPlacement(widget: WidgetId): LayoutEntry {
  return { widget, span: WIDGETS[widget].defaultSpan };
}

/** A fresh, unnamed, open section divider. */
export function newDivider(): DividerEntry {
  return { kind: "section", label: "" };
}

/**
 * The wire form for a PUT: items stripped to what is persisted. A divider
 * carries its collapse only when set. Round-trips at the shape the person left
 * it.
 */
export function toStored(entries: LayoutItem[]): StoredEntry[] {
  return entries.map((entry) => {
    if (isDivider(entry)) {
      const stored: StoredEntry = { kind: "section", label: entry.label };
      if (entry.collapsed) stored.collapsed = true;
      return stored;
    }
    const stored: StoredEntry = { widget: entry.widget, span: entry.span };
    // Snake_cased on the way out, and omitted entirely when the card overrides
    // nothing - `{}` would be a row claiming to have settings.
    if (entry.options) {
      stored.options = {
        period: entry.options.period,
        style: entry.options.style,
        agent_id: entry.options.agentId,
        user_id: entry.options.userId,
      };
    }
    return stored;
  });
}
