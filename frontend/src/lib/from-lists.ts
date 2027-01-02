import type { QueryClient, QueryKey } from "@tanstack/react-query";

/**
 * A thing some list on the way here has already read, so its own page opens with
 * its name and its tabs rather than with a skeleton. Only for a list whose rows
 * carry everything the page's own read does; that read still runs and replaces it.
 */
export function fromLists<T extends { id: string }>(
  client: QueryClient,
  lists: QueryKey,
  id: string,
): T | undefined {
  for (const [, page] of client.getQueriesData<{ items?: T[] }>({ queryKey: lists })) {
    const row = page?.items?.find((item) => item.id === id);
    if (row) return row;
  }
  return undefined;
}
