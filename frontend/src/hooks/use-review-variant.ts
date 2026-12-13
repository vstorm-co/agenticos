import { useSyncExternalStore } from "react";

function subscribe(onChange: () => void): () => void {
  window.addEventListener("popstate", onChange);
  return () => window.removeEventListener("popstate", onChange);
}

/**
 * The design variant a reviewer asked for with `?variants=<name>` (or
 * `?variant=<name>`), or null.
 *
 * Read from the address on the client only, so a page rendered on the server
 * needs no Suspense boundary around `useSearchParams` for a review switch.
 */
export function useReviewVariant(): string | null {
  return useSyncExternalStore(
    subscribe,
    () => {
      const query = new URLSearchParams(window.location.search);
      return query.get("variants") ?? query.get("variant");
    },
    () => null,
  );
}
