import type { ComponentType, ReactNode } from "react";

import { pages } from "virtual:local-pages";

import { localePrefixOf } from "@/lib/locale-routing";

export interface LocalRoute {
  /** Changes with the parameters, as Next remounts a screen for another record. */
  key: string;
  params: Record<string, string>;
  Page: ComponentType<{
    params: Promise<Record<string, string>>;
    searchParams: Promise<Record<string, string>>;
  }>;
  /** Next hands a page a promise, which has to be the same one on every render. */
  pageParams: Promise<Record<string, string>>;
  layouts: { key: string; Layout: ComponentType<{ children: ReactNode }> }[];
}

const compiled = pages.map((page) => {
  const names: string[] = [];
  const source = page.pattern.replace(/\[([^\]]+)\]/g, (_, name: string) => {
    names.push(name);
    return "([^/]+)";
  });
  return { ...page, names, test: new RegExp(`^${source}$`) };
});

const fill = (pattern: string, params: Record<string, string>) =>
  pattern.replace(/\[([^\]]+)\]/g, (_, name: string) => params[name] ?? "");

/** The path as the routes know it: no locale, no slash at the end. */
function bare(pathname: string): string {
  const prefix = localePrefixOf(pathname);
  const path = prefix ? pathname.slice(prefix.length + 1) : pathname;
  return path.replace(/\/+$/, "") || "/";
}

const loaded = new Map<string, LocalRoute>();
const loading = new Map<string, Promise<boolean>>();

/** The screen at a path, once `preloadPath` has brought it. */
export const routeAt = (pathname: string): LocalRoute | undefined => loaded.get(bare(pathname));

/** Load the code of the screen at `pathname`. False when this build does not hold it. */
export function preloadPath(pathname: string): Promise<boolean> {
  const path = bare(pathname);
  if (loaded.has(path)) return Promise.resolve(true);
  const underway = loading.get(path);
  if (underway) return underway;
  const page = compiled.find(({ test }) => test.test(path));
  if (!page) return Promise.resolve(false);

  const values = page.test.exec(path)!.slice(1).map(decodeURIComponent);
  const params = Object.fromEntries(page.names.map((name, index) => [name, values[index] ?? ""]));
  const load = Promise.all([page.page(), ...page.layouts.map((layout) => layout.load())])
    .then(([{ default: Page }, ...layouts]) => {
      loaded.set(path, {
        key: fill(page.pattern, params),
        params,
        Page: Page as LocalRoute["Page"],
        pageParams: Promise.resolve(params),
        layouts: page.layouts.map(({ pattern }, index) => ({
          key: pattern === "/" ? "/" : fill(pattern, params),
          Layout: layouts[index]!.default as ComponentType<{ children: ReactNode }>,
        })),
      });
      return true;
    })
    .finally(() => loading.delete(path));
  loading.set(path, load);
  return load;
}
