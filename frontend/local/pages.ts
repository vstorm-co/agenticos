import { readdirSync, readFileSync } from "node:fs";
import { dirname, join, relative } from "node:path";

import type { Plugin } from "vite";

/** One screen this build holds: its path pattern, and the files that draw it. */
export interface LocalPage {
  /** `/agents/[id]`, without the locale. */
  pattern: string;
  page: string;
  /** From the outermost, each with the path it belongs to. */
  layouts: { pattern: string; file: string }[];
}

const GROUP = /^\(.+\)$/;

function patternOf(folder: string): string {
  const segments = folder.split("/").filter((segment) => segment && !GROUP.test(segment));
  return `/${segments.join("/")}`;
}

/** A file that a browser can run: Next.js renders the rest on its server. */
function isLocal(file: string): boolean {
  const source = readFileSync(file, "utf8");
  if (/^\s*(?:\/\*[\s\S]*?\*\/\s*|\/\/.*\n\s*)*["']use client["']/.test(source)) return true;
  return !/async function|next\/headers|next-intl\/server|export (?:const|async function) (?:generateMetadata|dynamic|revalidate)|server-api/.test(
    source,
  );
}

/**
 * The signed-in screens: the dashboard, an app opened as a page of its own, and the
 * desktop app's small windows.
 * Consent for an outside client stays with the server, whose address it returns to.
 */
const FOLDERS = ["(dashboard)", "(viewer)/apps", "desktop"];

/**
 * The signed-in screens that need nothing from the Next.js server.
 *
 * Read from the files rather than listed by hand, so a new screen is in the app
 * as soon as it exists, and one that starts to need the server leaves it.
 */
export function localPages(root: string): LocalPage[] {
  const files = readdirSync(root, { recursive: true, encoding: "utf8" });
  const pages: LocalPage[] = [];
  for (const name of files) {
    if (!FOLDERS.some((folder) => name.startsWith(`${folder}/`))) continue;
    if (!name.endsWith("/page.tsx") || name.includes("[...")) continue;
    // Design previews for a developer's own server.
    if (name.startsWith("(dashboard)/dev/")) continue;
    const page = join(root, name);
    const layouts: LocalPage["layouts"] = [];
    for (let folder = dirname(page); folder !== root; folder = dirname(folder)) {
      const file = join(folder, "layout.tsx");
      if (files.includes(relative(root, file)))
        layouts.unshift({ pattern: patternOf(relative(root, folder)), file });
    }
    if ([page, ...layouts.map(({ file }) => file)].every(isLocal))
      pages.push({ pattern: patternOf(relative(root, dirname(page))), page, layouts });
  }
  // `/orgs/new` before `/orgs/[id]`: a named segment wins over a parameter.
  return pages.sort((left, right) =>
    left.pattern.replaceAll("[", "~") < right.pattern.replaceAll("[", "~") ? -1 : 1,
  );
}

const MODULE = "virtual:local-pages";

/** Serves `virtual:local-pages`: every local screen, each loaded when it is opened. */
export function localPagesPlugin(root: string): Plugin {
  return {
    name: "agenticos-local-pages",
    resolveId: (id) => (id === MODULE ? `\0${MODULE}` : undefined),
    load(id) {
      if (id !== `\0${MODULE}`) return undefined;
      const pages = localPages(root).map(
        ({ pattern, page, layouts }) =>
          `{ pattern: ${JSON.stringify(pattern)}, page: () => import(${JSON.stringify(page)}), layouts: [${layouts
            .map(
              (layout) =>
                `{ pattern: ${JSON.stringify(layout.pattern)}, load: () => import(${JSON.stringify(layout.file)}) }`,
            )
            .join(", ")}] }`,
      );
      return `export const pages = [${pages.join(",\n")}];`;
    },
  };
}
