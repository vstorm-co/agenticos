"use client";

import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";

import { qk } from "@/lib/query-keys";
import { fetchTableViewers } from "@/lib/table-viewers-api";
import { useLiveFeedStore } from "@/stores";
import type { TablePlace } from "@/stores/live-feed-store";

/**
 * How often the list is read again on its own. An arrival or a move is announced
 * and read at once; a tab that closed without saying so is only noticed by asking.
 */
const VIEWERS_REFRESH_MS = 30_000;

/** Who has this table open, and where in it, the reader included (#3902). */
export function useTableViewers(tableId: string) {
  return useQuery({
    queryKey: qk.tables.viewers(tableId),
    queryFn: () => fetchTableViewers(tableId),
    refetchInterval: VIEWERS_REFRESH_MS,
  });
}

/**
 * Tell the console's socket where this page is in a table, while it is mounted.
 *
 * One place per tab: the latest page to say so wins, and a page that goes away
 * forgets only its own place, never one another page set since.
 */
export function useViewing({ tableId, recordId, columnId }: TablePlace) {
  const setViewing = useLiveFeedStore((state) => state.setViewing);
  useEffect(() => {
    const here: TablePlace = { tableId, recordId, columnId };
    setViewing(here);
    return () => {
      if (useLiveFeedStore.getState().viewing === here) setViewing(null);
    };
  }, [tableId, recordId, columnId, setViewing]);
}
