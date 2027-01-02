import { useSyncExternalStore } from "react";

/**
 * Where the page's own list puts its count, search and filters: the line the page's
 * title and actions already take, so a list starts right under one line of controls.
 *
 * The header and the list are siblings a page composes, so the header offers its
 * place here and the list draws into it. The last header mounted owns the place.
 */
let slot: HTMLElement | null = null;
const listeners = new Set<() => void>();

/** A ref callback for the header's place; its cleanup gives the place back. */
export function offerPageToolbar(element: HTMLElement | null) {
  if (!element) return;
  set(element);
  return () => {
    if (slot === element) set(null);
  };
}

function set(next: HTMLElement | null) {
  slot = next;
  for (const notify of listeners) notify();
}

function subscribe(notify: () => void) {
  listeners.add(notify);
  return () => {
    listeners.delete(notify);
  };
}

/** The place on screen now, or null where the page has no header of its own. */
export function usePageToolbarSlot(): HTMLElement | null {
  return useSyncExternalStore(
    subscribe,
    () => slot,
    () => null,
  );
}
