/**
 * `next/navigation` for a console with no Next.js server behind it.
 *
 * Only what the console's client components use. A path this build does not hold
 * opens from the server, so every screen works before it is moved.
 */
import { createContext, use, useMemo } from "react";

import { useAddress } from "./location";
import { loadMessages, localeOf } from "../messages";
import { preloadPath } from "../routes";

export class Redirect extends Error {
  constructor(public readonly to: string) {
    super("NEXT_REDIRECT"); // i18n-exempt: control flow, never rendered
  }
}
export class NotFound extends Error {
  constructor() {
    super("NEXT_NOT_FOUND"); // i18n-exempt: control flow, never rendered
  }
}

export function redirect(to: string): never {
  throw new Redirect(to);
}
export const permanentRedirect = redirect;
export function notFound(): never {
  throw new NotFound();
}
export enum RedirectType {
  push = "push",
  replace = "replace",
}

export const ParamsContext = createContext<Record<string, string>>({});
export const useParams = <Params>() => use(ParamsContext) as Params;
export const usePathname = () => useAddress("pathname");

export function useSearchParams(): URLSearchParams {
  const search = useAddress("search");
  return useMemo(() => new URLSearchParams(search), [search]);
}

interface NavigateOptions {
  scroll?: boolean;
}

let latest = 0;

/** Go to `href` once its code is here, so the current screen stays until then. */
export async function navigate(
  href: string,
  method: "push" | "replace",
  { scroll = true }: NavigateOptions = {},
): Promise<void> {
  const target = new URL(href, window.location.href);
  const asked = ++latest;
  const [held] =
    target.origin === window.location.origin
      ? await Promise.all([preloadPath(target.pathname), loadMessages(localeOf(target.pathname))])
      : [false];
  // Another navigation started while this one's code was loading.
  if (asked !== latest) return;
  if (!held) {
    window.location[method === "push" ? "assign" : "replace"](target.href);
    return;
  }
  const address = target.pathname + target.search + target.hash;
  window.history[method === "push" ? "pushState" : "replaceState"](null, "", address);
  if (target.hash) {
    requestAnimationFrame(() => document.getElementById(target.hash.slice(1))?.scrollIntoView());
  } else if (scroll) window.scrollTo(0, 0);
}

const router = {
  push: (href: string, options?: NavigateOptions) => void navigate(href, "push", options),
  replace: (href: string, options?: NavigateOptions) => void navigate(href, "replace", options),
  prefetch: (href: string) => void preloadPath(new URL(href, window.location.href).pathname),
  back: () => window.history.back(),
  forward: () => window.history.forward(),
  // There is no server render to ask for again: queries refetch on their own.
  refresh: () => undefined,
};

export const useRouter = () => router;
