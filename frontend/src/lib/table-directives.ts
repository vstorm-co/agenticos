/**
 * Live blocks in a record's Markdown document, written as fenced directives.
 *
 * The document stays plain Markdown in its `rich_text` cell: a block is a fenced
 * code block whose language names the directive and whose lines are `key: value`
 * pairs. The page and the cell editor render the ones this module recognises;
 * anything else - an unknown name, a missing or malformed key - stays a code
 * block, so a document never loses text to a parser that disagrees with it.
 */

export const VIEW_LAYOUTS = ["table", "list", "board", "calendar"] as const;
export type ViewLayout = (typeof VIEW_LAYOUTS)[number];

export const CHART_TYPES = ["bar", "line", "pie"] as const;
export type ChartType = (typeof CHART_TYPES)[number];

/** Rows a linked view shows at most: a page is not the place to page through a table. */
export const MAX_VIEW_ROWS = 50;
export const DEFAULT_VIEW_ROWS = 10;

/** Rows of another table that stay live on the page, read with the reader's own access. */
export interface ViewDirective {
  kind: "view";
  table: string;
  /** A saved view of that table, whose filters and sort it follows. */
  view: string | null;
  layout: ViewLayout;
  /** A link column of that table: only rows linking to the record on this page. */
  linksHere: string | null;
  limit: number;
}

/** A chart of one column of another table, counted or summed by another. */
export interface ChartDirective {
  kind: "chart";
  table: string;
  type: ChartType;
  /** The column the bars, points or slices are grouped by. */
  group: string;
  /** A number column summed per group; `null` counts the records instead. */
  value: string | null;
  title: string | null;
}

export type TableDirective = ViewDirective | ChartDirective;

export const DIRECTIVE_LANGUAGES = { view: "table-view", chart: "table-chart" } as const;

const ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** The block's `key: value` lines, or `null` when a line is neither one nor blank. */
function fields(source: string): Map<string, string> | null {
  const found = new Map<string, string>();
  for (const line of source.split("\n")) {
    if (!line.trim()) continue;
    const match = /^\s*([a-z-]+)\s*:\s*(.*?)\s*$/.exec(line);
    if (!match?.[1] || found.has(match[1])) return null;
    found.set(match[1], match[2] ?? "");
  }
  return found;
}

function id(value: string | undefined): string | null | undefined {
  if (value === undefined || value === "") return null;
  return ID.test(value) ? value.toLowerCase() : undefined;
}

function oneOf<T extends string>(options: readonly T[], value: string | undefined, fallback: T) {
  if (value === undefined || value === "") return fallback;
  return (options as readonly string[]).includes(value) ? (value as T) : undefined;
}

function parseView(found: Map<string, string>): ViewDirective | null {
  const known = new Set(["table", "view", "layout", "links-here", "limit"]);
  if ([...found.keys()].some((key) => !known.has(key))) return null;
  const table = id(found.get("table"));
  const view = id(found.get("view"));
  const linksHere = id(found.get("links-here"));
  const layout = oneOf(VIEW_LAYOUTS, found.get("layout"), "table");
  const written = found.get("limit");
  const limit = written === undefined || written === "" ? DEFAULT_VIEW_ROWS : Number(written);
  if (!table || view === undefined || linksHere === undefined || layout === undefined) return null;
  if (!Number.isInteger(limit) || limit < 1 || limit > MAX_VIEW_ROWS) return null;
  return { kind: "view", table, view, layout, linksHere, limit };
}

function parseChart(found: Map<string, string>): ChartDirective | null {
  const known = new Set(["table", "type", "group", "value", "title"]);
  if ([...found.keys()].some((key) => !known.has(key))) return null;
  const table = id(found.get("table"));
  const group = id(found.get("group"));
  const value = id(found.get("value"));
  const type = oneOf(CHART_TYPES, found.get("type"), "bar");
  if (!table || !group || value === undefined || type === undefined) return null;
  return { kind: "chart", table, type, group, value, title: found.get("title") || null };
}

/** The directive a fenced block holds, or `null` when it should render as code. */
export function parseDirective(
  language: string | undefined,
  source: string,
): TableDirective | null {
  if (language !== DIRECTIVE_LANGUAGES.view && language !== DIRECTIVE_LANGUAGES.chart) return null;
  const found = fields(source);
  if (!found) return null;
  return language === DIRECTIVE_LANGUAGES.view ? parseView(found) : parseChart(found);
}

/** The fenced block that writes `directive`, ready to insert into a document. */
export function directiveBlock(directive: TableDirective): string {
  const lines =
    directive.kind === "view"
      ? [
          ["table", directive.table],
          ["view", directive.view],
          ["layout", directive.layout],
          ["links-here", directive.linksHere],
          ["limit", directive.limit === DEFAULT_VIEW_ROWS ? null : String(directive.limit)],
        ]
      : [
          ["table", directive.table],
          ["type", directive.type],
          ["group", directive.group],
          ["value", directive.value],
          // A line break would end the key: the title is one line.
          ["title", directive.title?.replace(/\s+/g, " ").trim() || null],
        ];
  const body = lines
    .filter((entry): entry is [string, string] => entry[1] !== null)
    .map(([key, value]) => `${key}: ${value}`)
    .join("\n");
  return `\`\`\`${DIRECTIVE_LANGUAGES[directive.kind]}\n${body}\n\`\`\``;
}

/** The address of a record's page, which a mention links to. */
export function recordMention(title: string, tableId: string, recordId: string): string {
  const label = title.replace(/[[\]\\]/g, "\\$&").trim() || recordId;
  return `[${label}](/tables/${tableId}/records/${recordId})`;
}
