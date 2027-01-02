import { DUSK_PASTELS } from "./avatar-blob";
import type { WikiGraph, WikiPage } from "./wiki-graph";

export interface WikiArea {
  /** The folder's path; `""` for files at the top. */
  folder: string;
  tint: string;
  x: number;
  y: number;
  radius: number;
}

export interface WikiDot {
  page: WikiPage;
  tint: string;
  x: number;
  y: number;
  radius: number;
}

export interface WikiLine {
  source: string;
  target: string;
  /** An SVG path in the same coordinates as the areas and the dots. */
  path: string;
}

/** Room for a dot and two lines of its name, between one file and the next. */
const SPACING = 78;
const AREA_EDGE = 64;
const AREA_GAP = 28;
/** The folder's name, over its area. */
const AREA_TITLE = 40;
const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));
/** How far a line leaves the straight way, as a share of its length. */
const BEND = 0.14;

export function wikiFolder(path: string): string {
  return path.split("/").filter(Boolean).slice(0, -1).join("/");
}

/** One colour per folder, the same on the dots, the areas and the files' cards. */
export function wikiTints(pages: readonly WikiPage[]): Map<string, string> {
  const folders = [...new Set(pages.map((page) => wikiFolder(page.path)))].sort();
  return new Map(
    folders.map((folder, index) => [folder, DUSK_PASTELS[index % DUSK_PASTELS.length] as string]),
  );
}

/**
 * Every folder as a circle with its files inside, laid out in rows.
 *
 * Fixed for a given set of files: nothing settles, drifts or moves when the
 * files are read again, so a reader finds a file where it was.
 *
 * @param aspect How much wider than tall the picture should come out.
 */
export function layoutAreas(graph: WikiGraph, aspect: number) {
  const degree = new Map<string, number>();
  for (const { source, target } of graph.edges)
    for (const path of [source, target]) degree.set(path, (degree.get(path) ?? 0) + 1);
  const linksOf = (page: WikiPage) => degree.get(page.path) ?? 0;

  const folders = [...wikiTints(graph.pages)]
    .map(([folder, tint]) => {
      const pages = graph.pages
        .filter((page) => wikiFolder(page.path) === folder)
        .sort((a, b) => linksOf(b) - linksOf(a) || a.path.localeCompare(b.path));
      const radius = pages.length === 1 ? 104 : SPACING * Math.sqrt(pages.length) + AREA_EDGE;
      return { folder, tint, pages, radius };
    })
    .sort((a, b) => b.radius - a.radius || a.folder.localeCompare(b.folder));

  const surface = folders.reduce((sum, { radius }) => sum + (radius * 2) ** 2, 0);
  const rowWidth = Math.sqrt(surface) * aspect;
  const rows: { width: number; items: typeof folders }[] = [];
  for (const item of folders) {
    const row = rows.at(-1);
    const width = item.radius * 2;
    if (row && row.width + AREA_GAP + width <= rowWidth) {
      row.items.push(item);
      row.width += AREA_GAP + width;
    } else rows.push({ width, items: [item] });
  }

  const areas: WikiArea[] = [];
  const dots: WikiDot[] = [];
  let top = 0;
  for (const row of rows) {
    const height = Math.max(...row.items.map((item) => item.radius * 2));
    let left = -row.width / 2;
    for (const { folder, tint, pages, radius } of row.items) {
      const x = left + radius;
      const y = top + AREA_TITLE + height / 2;
      areas.push({ folder, tint, x, y, radius });
      dots.push(...inside(pages, x, y).map((dot) => ({ ...dot, tint, radius: size(dot.page) })));
      left += radius * 2 + AREA_GAP;
    }
    top += AREA_TITLE + height + AREA_GAP;
  }

  const byPath = new Map(dots.map((dot) => [dot.page.path, dot]));
  const lines = graph.edges.flatMap(({ source, target }): WikiLine[] => {
    const from = byPath.get(source);
    const to = byPath.get(target);
    if (!from || !to) return [];
    const bendX = (from.x + to.x) / 2 - (to.y - from.y) * BEND;
    const bendY = (from.y + to.y) / 2 + (to.x - from.x) * BEND;
    return [{ source, target, path: `M ${from.x} ${from.y} Q ${bendX} ${bendY} ${to.x} ${to.y}` }];
  });
  return { areas, dots, lines };

  function size(page: WikiPage): number {
    return Math.min(14, 7 + Math.sqrt(linksOf(page)) * 2);
  }
}

/** The most linked file in the middle, the rest around it like seeds in a sunflower. */
function inside(pages: readonly WikiPage[], x: number, y: number) {
  if (pages.length === 1) return pages.map((page) => ({ page, x, y }));
  const seeds = pages.map((page, index) => {
    const reach = SPACING * Math.sqrt(index + 0.5);
    const angle = index * GOLDEN_ANGLE;
    return { page, x: Math.cos(angle) * reach, y: Math.sin(angle) * reach };
  });
  const middle = (axis: "x" | "y") =>
    seeds.reduce((sum, seed) => sum + seed[axis], 0) / seeds.length;
  const [offX, offY] = [middle("x"), middle("y")];
  return seeds.map((seed) => ({ page: seed.page, x: x + seed.x - offX, y: y + seed.y - offY }));
}

export function matchesWikiPage(page: WikiPage, search: string): boolean {
  const query = search.trim().toLocaleLowerCase().replace(/^#/, "");
  return [page.title, page.path, ...page.tags, ...page.aliases].some((value) =>
    value.toLocaleLowerCase().includes(query),
  );
}
