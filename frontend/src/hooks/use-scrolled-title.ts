"use client";

import { useEffect, useState } from "react";

/**
 * The page's title once it has scrolled up under the phone's top bar, `null`
 * while it is still in view: the bar then carries it, as an iPhone's navigation
 * bar takes over a large title scrolled out of sight.
 *
 * The title is the first `h1` in `#main`, which a page can replace as it loads,
 * so the heading is looked for again whenever the page changes. A heading that
 * holds more than its words - a date above a greeting - names them in
 * `data-compact-title`. Off where the
 * bar is not drawn: the chat's streaming transcript would be watched for nothing.
 */
export function useScrolledTitle(pathname: string, enabled: boolean): string | null {
  const [title, setTitle] = useState<string | null>(null);
  useEffect(() => {
    const main = enabled ? document.getElementById("main") : null;
    if (main === null) return;
    let heading: HTMLElement | null = null;
    let inView = true;
    const publish = () =>
      setTitle(
        heading !== null && !inView
          ? heading.dataset.compactTitle || heading.textContent?.trim() || null
          : null,
      );
    const seen = new IntersectionObserver(
      (entries) => {
        const entry = entries.at(-1);
        if (entry === undefined || entry.target !== heading) return;
        inView = entry.isIntersecting;
        publish();
      },
      { root: main },
    );
    const find = () => {
      const next = main.querySelector<HTMLElement>("h1");
      if (next !== heading) {
        if (heading !== null) seen.unobserve(heading);
        heading = next;
        inView = true;
        if (heading !== null) seen.observe(heading);
      }
      publish();
    };
    find();
    const changes = new MutationObserver(find);
    changes.observe(main, { childList: true, subtree: true, characterData: true });
    return () => {
      changes.disconnect();
      seen.disconnect();
      setTitle(null);
    };
  }, [pathname, enabled]);
  return title;
}
