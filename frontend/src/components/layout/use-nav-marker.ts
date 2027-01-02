"use client";

import { useLayoutEffect, useRef, type RefObject } from "react";

import { prefersReducedMotion } from "@/lib/motion";

const TRAVEL_MS = 280;

/** Where a row sits in the column, whatever it is nested in and however far it is scrolled. */
function placeIn(column: HTMLElement, row: HTMLElement) {
  const outer = column.getBoundingClientRect();
  const inner = row.getBoundingClientRect();
  return {
    top: inner.top - outer.top,
    left: inner.left - outer.left,
    width: inner.width,
    height: inner.height,
  };
}

type Place = ReturnType<typeof placeIn>;

/**
 * The fill behind the page you are on, travelling to the row you opened.
 *
 * Each row paints its own fill; only for the trip is it left to a stand-in that
 * moves between the two, so a column that is not animating is the plain column.
 */
export function useNavMarker(nav: RefObject<HTMLElement | null>, pathname: string): void {
  const last = useRef<{ href: string | null; place: Place } | null>(null);

  useLayoutEffect(() => {
    const column = nav.current;
    const row = column?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!column || !row) {
      last.current = null;
      return;
    }
    const from = last.current;
    const to = placeIn(column, row);
    const href = row.getAttribute("href");
    last.current = { href, place: to };
    if (
      from === null ||
      from.href === href ||
      from.place.width === 0 ||
      to.width === 0 ||
      typeof column.animate !== "function" ||
      prefersReducedMotion()
    )
      return;

    const marker = document.createElement("div");
    marker.setAttribute("aria-hidden", "true");
    marker.className = "bg-nav-active pointer-events-none absolute rounded-lg";
    Object.assign(marker.style, {
      top: `${to.top}px`,
      left: `${to.left}px`,
      width: `${to.width}px`,
      height: `${to.height}px`,
    });
    // First in the column, so every row paints over it.
    column.prepend(marker);
    row.setAttribute("data-nav-arrived", "");
    const trip = marker.animate(
      [
        {
          transform: `translate(${from.place.left - to.left}px, ${from.place.top - to.top}px)`,
          width: `${from.place.width}px`,
        },
        { transform: "none", width: `${to.width}px` },
      ],
      { duration: TRAVEL_MS, easing: "cubic-bezier(0.22, 1, 0.36, 1)" },
    );
    const settle = () => {
      marker.remove();
      row.removeAttribute("data-nav-arrived");
    };
    trip.onfinish = settle;
    return () => {
      trip.cancel();
      settle();
    };
  }, [nav, pathname]);
}
