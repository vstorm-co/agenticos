"use client";

import { usePathname } from "next/navigation";
import { useEffect, useLayoutEffect, useRef } from "react";

import { PHONE_QUERY } from "@/hooks/use-phone-layout";
import { stripLocale } from "@/lib/active-route";
import { directionFor } from "@/lib/navigation-direction";
import { PAGE_CLEARANCE } from "@/lib/page-clearance";
import { isSwapping, pageArrived, swapOnClick } from "@/lib/page-swap";
import { settleSkeletons } from "@/lib/settle";
import { cn } from "@/lib/utils";

/**
 * Routes that scroll inside their own panes, not in `main`.
 *
 * `min-h-0` is what stops this box growing with its content, so the pane below
 * it scrolls instead of the page. Chat needs the constrained chain: a flex
 * item's `min-height: 0` is a floor, not a ceiling, so the chat page setting it
 * on its own root does NOT stop this box's min-content from growing to the
 * transcript's height. The workflow editor needs it for the same reason: its
 * palette and property panel scroll inside a workspace that fills the window.
 * Memory's list scrolls under its tabs and search, which stay in view. A
 * knowledge base's page scrolls its documents inside their card, keeping the
 * tabs above and the pager below in view.
 */
const OWN_SCROLL_PANE =
  /\/(?:chat|room|runs|projects\/[^/]+)(?:\/|$)|\/admin\/(?:users|organizations)\/?$|\/workflows\/[^/]+$|\/settings\/memory\/?$|\/rag\/[^/]+\/?$/;

/**
 * One that does so only beside a wide screen's sidebar: the permission matrix
 * scrolls in its card there. On a phone the roles above it already outgrow the
 * window, and a box that does not grow with them leaves the last card under the
 * navigation bar with nothing left to scroll.
 */
const WIDE_SCROLL_PANE = /\/orgs\/[^/]+\/roles\/?$/;

/**
 * Routes that place their own room under themselves, lower down.
 *
 * These workspaces reach the bottom edge of the viewport:
 *
 * - **`/chat` and `/room`**, whose composer belongs on that edge. Room beneath a fixed
 *   control is a gap under it, so the page takes none at all.
 * - **`/workflows/<id>`**, the editor, whose workspace ends at that edge with
 *   its own margin.
 * - **`/runs`**, whose history and inspector fill the available viewport.
 *   Activity owns the bottom margin around both independently scrolling panes.
 */
const OWN_BOTTOM_ROOM = /\/(?:chat|room|runs|projects\/[^/]+)(?:\/|$)|\/workflows\/[^/]+$/;

/** Of those, the ones that end on the edge without asking for the phone bar's room themselves. */
const EDGE_PANE = /\/projects\/[^/]+(?:\/|$)|\/workflows\/[^/]+$/;

// Keep shared layouts mounted: keying the frame by pathname also reset their
// forms, scroll positions and queries, even when only a sibling tab changed.
export function PageTransition({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const workflowRunPage = /^\/workflows\/(?:runs|[^/]+\/runs(?:\/[^/]+)?)\/?$/.test(
    stripLocale(pathname),
  );
  const frame = useRef<HTMLDivElement>(null);
  const direction = directionFor(pathname);

  // On the window, ahead of every listener on the document: they see the click once,
  // when the swap lets it through.
  useEffect(() => {
    window.addEventListener("click", swapOnClick, true);
    return () => window.removeEventListener("click", swapOnClick, true);
  }, []);

  useEffect(() => (frame.current ? settleSkeletons(frame.current) : undefined), []);

  // The entrance of a page no swap is drawing: one opened from code or by Back,
  // one that took too long, or a browser without view transitions.
  // The shared layout survives navigation. A CSS entrance alone would only play
  // on the first mount and when switching direction, skipping consecutive links.
  useLayoutEffect(() => {
    const node = frame.current;
    const root = document.documentElement;
    pageArrived();
    if (
      !node?.animate ||
      isSwapping() ||
      root.dataset.motion === "reduce" ||
      root.hasAttribute("data-phone-pop") ||
      root.hasAttribute("data-edge-drawer") ||
      document.querySelector("[data-edge-drawer-panel]")
    )
      return;

    const phone =
      root.matches('[data-shell="ios"], [data-shell="android"]') ||
      window.matchMedia(PHONE_QUERY).matches;
    const aside = direction === "back" ? "translateX(-12px)" : "translateX(18px)";
    const motion = node.animate(
      [
        phone
          ? { opacity: 0.88, transform: aside }
          : // The page before it is gone already: from nothing, this read as a blink.
            { opacity: 0.35, transform: "none" },
        { opacity: 1, transform: "none" },
      ],
      { duration: phone ? 260 : 180, easing: "cubic-bezier(0.2, 0.75, 0.18, 1)" },
    );
    return () => motion.cancel();
  }, [pathname, direction]);

  return (
    // Everywhere else the room under a page is declared here, and this is the
    // one place it paints: `main` scrolls, but `main` is not where its own
    // bottom padding lands - `DeploymentGate` wraps this in a `min-h-0 flex-1`
    // box, so a long page overflows that box and `main`'s padding edge stays
    // where the shorter box ended, buried mid-content and measured at 0px below
    // the last card at every width (#933). This box grows with its content, so
    // padding here is painted after the last element.
    <div
      ref={frame}
      data-own-foot={(EDGE_PANE.test(pathname) && !workflowRunPage) || undefined}
      className={cn(
        "page-enter flex flex-1 flex-col",
        OWN_SCROLL_PANE.test(pathname) && !workflowRunPage && "min-h-0",
        WIDE_SCROLL_PANE.test(pathname) && "md:min-h-0",
        (!OWN_BOTTOM_ROOM.test(pathname) || workflowRunPage) && PAGE_CLEARANCE,
      )}
    >
      {children}
    </div>
  );
}
