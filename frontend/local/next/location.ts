import { useSyncExternalStore } from "react";

/** The address, for the parts of the console that ask Next.js for it. */
const listeners = new Set<() => void>();
const announce = () => listeners.forEach((listener) => listener());

let watching = false;

/** `setUrlParam` and others write to `history` themselves, which reports nothing. */
export function watchHistory(): void {
  if (watching) return;
  watching = true;
  for (const method of ["pushState", "replaceState"] as const) {
    const native = window.history[method].bind(window.history);
    window.history[method] = (...args) => {
      native(...args);
      // Not while React renders or commits: a page may write its address in an effect.
      queueMicrotask(announce);
    };
  }
  window.addEventListener("popstate", announce);
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useAddress<Part extends "pathname" | "search">(part: Part): string {
  return useSyncExternalStore(subscribe, () => window.location[part]);
}
