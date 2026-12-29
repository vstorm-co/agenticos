import type { QueryClient } from "@tanstack/react-query";

/**
 * Drop the cached data no view is showing, so a long-lived session sheds what it
 * accumulated instead of needing a restart.
 *
 * Only data the app can fetch again goes: a query still being fetched, or waiting
 * for the network to come back, keeps its request, and one with no fetch function holds state written straight into the
 * cache (`setQueryData`) that nothing could bring back.
 */
export function releaseUnobservedQueries(client: QueryClient): void {
  const cache = client.getQueryCache();
  for (const query of cache.getAll()) {
    if (query.getObserversCount() > 0) continue;
    if (query.state.fetchStatus !== "idle") continue;
    if (typeof query.options.queryFn !== "function") continue;
    cache.remove(query);
  }
}
