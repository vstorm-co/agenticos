"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { cn } from "@/lib/utils";
import { NAVIGATION_START, navigationDestination } from "@/lib/navigation-progress";

/** A navigation faster than this shows nothing: a bar that blinks reads as a glitch. */
export const SHOW_AFTER_MS = 120;
/** How long the finished bar takes to fill and fade. */
export const FINISH_MS = 260;
/** A click whose navigation never arrives - cancelled, or refused - lets the bar go. */
export const GIVE_UP_MS = 15_000;

/**
 * The link a click is about to follow inside the console, or `null` for one the
 * browser handles itself: a new tab, a download, another site, or the page
 * already open.
 */
export function navigationTarget(event: MouseEvent): URL | null {
  if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
    return null;
  }
  const anchor = event.target instanceof Element ? event.target.closest("a[href]") : null;
  if (!(anchor instanceof HTMLAnchorElement)) return null;
  if ((anchor.target && anchor.target !== "_self") || anchor.hasAttribute("download")) return null;
  return navigationDestination(anchor.href);
}

type Phase = "idle" | "pending" | "done";

function clearAll(timers: { current: number[] }): void {
  for (const id of timers.current) window.clearTimeout(id);
  timers.current = [];
}

/**
 * A thin bar along the top edge while a click on a link is on its way to the
 * next page. The App Router keeps the old page on screen until the new one is
 * ready, so without it a slow navigation - a route compiled on first visit in
 * development, a large page's code on a slow connection - looked like a click
 * that did nothing.
 *
 * Started by the click itself, in the capture phase, before `next/link` takes
 * it over; finished when the address changes. Neutral ink, as every signal in
 * the console is, and still under reduced motion.
 */
export function NavigationProgress() {
  const t = useTranslations("nav");
  const location = `${usePathname()}?${useSearchParams().toString()}`;
  // The page a shown bar is waiting to leave. The phase is read off it and the
  // current location on every render, so no ordering of the click's timers, the
  // router's transition and its commit can leave the bar behind on a new page.
  const [waitingOn, setWaitingOn] = useState<string | null>(null);
  const committed = useRef(location);
  const timers = useRef<number[]>([]);

  // At the commit rather than after it: a timer due in the gap between the two
  // would show a bar for a page that has already arrived.
  useLayoutEffect(() => {
    committed.current = location;
    clearAll(timers);
  }, [location]);

  useEffect(() => {
    const start = () => {
      clearAll(timers);
      const from = committed.current;
      timers.current = [
        window.setTimeout(() => {
          if (committed.current === from) setWaitingOn(from);
        }, SHOW_AFTER_MS),
        window.setTimeout(() => setWaitingOn(null), GIVE_UP_MS),
      ];
    };
    const onClick = (event: MouseEvent) => {
      if (navigationTarget(event) !== null) start();
    };
    document.addEventListener("click", onClick, { capture: true });
    window.addEventListener(NAVIGATION_START, start);
    return () => {
      document.removeEventListener("click", onClick, { capture: true });
      window.removeEventListener(NAVIGATION_START, start);
      clearAll(timers);
    };
  }, []);

  const phase: Phase = waitingOn === null ? "idle" : location === waitingOn ? "pending" : "done";

  useEffect(() => {
    if (phase !== "done") return;
    const id = window.setTimeout(() => setWaitingOn(null), FINISH_MS);
    return () => window.clearTimeout(id);
  }, [phase]);

  if (phase === "idle") return null;
  return (
    <div
      role="progressbar"
      aria-label={t("loadingPage")}
      data-phase={phase}
      className="pointer-events-none fixed inset-x-0 top-0 z-[200] h-0.5 max-md:top-[env(safe-area-inset-top)]"
    >
      {phase === "pending" && (
        <div
          data-phone-loading
          className="bg-card text-foreground border-border mx-auto mt-3 grid size-9 place-items-center rounded-full border shadow-md md:hidden"
        >
          <span className="size-4 animate-spin rounded-full border-2 border-current border-r-transparent motion-reduce:animate-none" />
        </div>
      )}
      <div
        className={cn(
          "bg-foreground/70 h-full origin-left max-md:hidden",
          phase === "pending"
            ? "animate-[nav-progress_8s_cubic-bezier(0.08,0.7,0.2,1)_forwards] motion-reduce:scale-x-90 motion-reduce:animate-none"
            : "scale-x-100 opacity-0 transition-[transform,opacity] duration-[260ms] ease-out",
        )}
      />
    </div>
  );
}
