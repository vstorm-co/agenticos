"use client";

import { useLayoutEffect, useRef, type MouseEvent, type RefObject } from "react";
import { PHONE_QUERY } from "@/hooks/use-phone-layout";
import { stripLocale } from "@/lib/active-route";

const ROW = 'a[data-slot="phone-resource-row"]';

interface RowVisit {
  list: string;
  detail: string;
  href: string;
  search: string;
  offset: number;
}

function scrollParent(row: HTMLElement, main: HTMLElement): HTMLElement {
  for (let node = row.parentElement; node && node !== main; node = node.parentElement) {
    if (
      node.scrollHeight > node.clientHeight &&
      /^(auto|scroll)$/.test(getComputedStyle(node).overflowY)
    )
      return node;
  }
  return main;
}

/** Follow a single list → detail → list visit in the persistent console frame.
 * The row may move while away, so restore its place on screen, not a scrollTop. */
export function usePhoneRowReturn(main: RefObject<HTMLElement | null>, pathname: string) {
  const visit = useRef<RowVisit | null>(null);

  useLayoutEffect(() => {
    const saved = visit.current;
    const viewport = main.current;
    if (!saved || pathname === saved.detail) return;
    visit.current = null;
    if (
      !viewport ||
      pathname !== saved.list ||
      location.search !== saved.search ||
      !matchMedia(PHONE_QUERY).matches
    )
      return;

    // Data can arrive after the route commits. Never interrupt a new gesture
    // or a field the reader has already started editing.
    const stop = () => {
      observer.disconnect();
      clearTimeout(timer);
      cancelAnimationFrame(frame);
      document.removeEventListener("pointerdown", stop, true);
      document.removeEventListener("keydown", stop, true);
      viewport.removeEventListener("wheel", stop);
    };
    const restore = () => {
      if (
        location.search !== saved.search ||
        !matchMedia(PHONE_QUERY).matches ||
        document.querySelector('[aria-modal="true"]') ||
        document.activeElement?.matches("input,textarea,select,[contenteditable]")
      )
        return stop();
      const row = Array.from(viewport.querySelectorAll<HTMLAnchorElement>(ROW)).find(
        (link) => link.href === saved.href && link.getClientRects().length,
      );
      if (!row) return;
      stop();
      row.setAttribute("data-resumed", "");
      const scroller = scrollParent(row, viewport);
      // The shell enables smooth scrolling on main. The list must already be
      // in place as the outgoing screen slides away.
      scroller.scrollBy({
        top: row.getBoundingClientRect().top - viewport.getBoundingClientRect().top - saved.offset,
        behavior: "instant",
      });
      row.focus({ preventScroll: true });
    };
    const observer = new MutationObserver(restore);
    const timer = setTimeout(stop, 2500);
    const frame = requestAnimationFrame(restore);
    observer.observe(viewport, { childList: true, subtree: true });
    document.addEventListener("pointerdown", stop, true);
    document.addEventListener("keydown", stop, true);
    viewport.addEventListener("wheel", stop, { passive: true });
    return stop;
  }, [main, pathname]);

  return (event: MouseEvent<HTMLElement>) => {
    if (
      event.button !== 0 ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey ||
      !(event.target instanceof Element)
    )
      return;
    const row = event.target.closest<HTMLAnchorElement>(ROW);
    if (
      !row ||
      row.target ||
      row.origin !== location.origin ||
      !event.currentTarget.contains(row) ||
      !matchMedia(PHONE_QUERY).matches
    )
      return;
    visit.current = {
      list: pathname,
      detail: stripLocale(row.pathname),
      href: row.href,
      search: location.search,
      offset: row.getBoundingClientRect().top - event.currentTarget.getBoundingClientRect().top,
    };
  };
}
