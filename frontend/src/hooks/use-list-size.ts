import { useEffect, useSyncExternalStore } from "react";

const PREFIX = "agenticos:list-size:";
/** Rows a list is drawn with before this browser has seen it: about one screen. */
const UNSEEN = 6;
/** More than fits on a screen says nothing more. */
const MOST = 9;

const neverChanges = () => () => undefined;

function read(list: string): number {
  try {
    const seen = Number(localStorage.getItem(PREFIX + list));
    return seen > 0 ? seen : UNSEEN;
  } catch {
    return UNSEEN;
  }
}

/**
 * How many placeholders a list loads with: as many things as it held last time
 * in this browser, so three apps do not first show as six. `count` is what the
 * list holds now, or `undefined` until that is known.
 */
export function useListSize(list: string, count: number | undefined): number {
  useEffect(() => {
    if (count === undefined || count === 0) return;
    try {
      localStorage.setItem(PREFIX + list, String(Math.min(count, MOST)));
    } catch {
      // Storage can be full or blocked; the next visit then opens with the default.
    }
  }, [list, count]);
  return useSyncExternalStore(
    neverChanges,
    () => read(list),
    () => UNSEEN,
  );
}
