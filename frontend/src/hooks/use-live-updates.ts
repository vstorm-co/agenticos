"use client";

import { useCallback, useEffect, useMemo, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { usePublicConfig } from "@/components/public-config/public-config-provider";
import { useWebSocket } from "@/hooks/use-websocket";
import { invalidateSoon } from "@/lib/coalesced-invalidation";
import { announceChange, staleQueries } from "@/lib/live-updates";
import { resetCredentialCatalogs } from "@/lib/provider-catalog-cache";
import { resetTenantState, useAuthStore, useLiveFeedStore, useOrgStore } from "@/stores";
import type { TablePlace } from "@/stores/live-feed-store";
import type { ChangeEvent } from "@/types/change-events";

/** How often a tab on a table says it is still there, well inside the server's 45 s. */
export const TABLE_HEARTBEAT_MS = 20_000;

function viewingFrame(place: TablePlace | null) {
  return {
    type: "viewing",
    table_id: place?.tableId ?? null,
    record_id: place?.recordId ?? null,
    column_id: place?.columnId ?? null,
  };
}

/**
 * Keep the console's cached answers current with changes made elsewhere (#2061).
 *
 * One socket per tab, to `/ws/events` for the active organization. Each event
 * the server lets through - it filters by what this member may read - marks the
 * matching queries stale, so a list or a detail with nothing local refetches in
 * place, and is announced to any page holding a draft of that row, which decides
 * for itself whether to adopt the new values or ask first.
 *
 * Opened again whenever the access token changes: a live socket is reused as it
 * is, and one the server refused at the handshake is retried with the new token.
 * A different person - an impersonation, another account - is a new socket, so
 * the stream never keeps hearing what the previous principal could see.
 * Ordinary disconnects retain the console's cached data. A server close with
 * 4403 explicitly revokes membership, session or key: tenant state and mounted
 * query data are reset immediately, then permissions decide whether to recover
 * a removed organization or handle a refused session.
 */
export function useLiveUpdates(): void {
  const queryClient = useQueryClient();
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const accessToken = useAuthStore((state) => state.accessToken);
  const principal = useAuthStore((state) => state.user?.id);
  const { wsUrl: wsOrigin } = usePublicConfig();
  const url = useMemo(
    () =>
      `${wsOrigin}/api/v1/ws/events?organization_id=${encodeURIComponent(activeOrgId ?? "")}&conversation_events=true`,
    [wsOrigin, activeOrgId],
  );
  const protocols = useCallback(() => {
    const token = useAuthStore.getState().accessToken;
    return token ? [`access_token.${token}`, "events"] : undefined;
  }, []);
  const onMessage = useCallback(
    (message: MessageEvent) => {
      const event = JSON.parse(String(message.data)) as ChangeEvent;
      // Invalidating alone keeps the previous account's models visible while
      // refetching; reset also cancels old reads and clears mounted observers.
      if (event.resource === "secret") void resetCredentialCatalogs(queryClient, event.id);
      // Gathered with this tab's own refreshes: the feed echoes the change the
      // tab just made, and both used to refetch the same list.
      for (const queryKey of staleQueries(event)) {
        void invalidateSoon(queryClient, queryKey);
      }
      announceChange(event);
    },
    [queryClient],
  );
  const setConnected = useLiveFeedStore((state) => state.setConnected);
  // Every address this tab's feed has been open on. A socket that comes back to
  // one - after a drop, or after a visit to another organization, whose feed was
  // the one open meanwhile - missed whatever changed there, and the queries that
  // lean on the feed - a dashboard holds its answers for half an hour - would
  // show the old rows until then, so every cached answer is marked stale. An
  // address opened for the first time is an organization whose queries are new
  // keys, already being fetched.
  const openedOn = useRef<Set<string>>(new Set());
  const onOpen = useCallback(() => {
    if (openedOn.current.has(url)) void queryClient.invalidateQueries();
    openedOn.current.add(url);
    setConnected(true);
  }, [queryClient, setConnected, url]);
  const onClose = useCallback(
    (event: CloseEvent) => {
      setConnected(false);
      if (event.code === 4403) {
        // The server rechecked membership/session/key and refused it. Reset
        // mounted observers too: removing cache entries alone leaves their
        // previous payloads visible. Permissions reauthorize before the UI
        // reveals them; ActiveOrgGuard distinguishes a removed org from a 401.
        resetTenantState();
        void queryClient.resetQueries();
      }
    },
    [queryClient, setConnected],
  );
  const { connect, disconnect, sendMessage } = useWebSocket({
    url,
    protocols,
    identity: principal,
    onMessage,
    onOpen,
    onClose,
  });

  // Where in a table this tab is (#3902): said when the socket opens - a new
  // socket is a stranger to the server - whenever it changes, and on a heartbeat
  // while it stays. Leaving is said once; a page that is not a table says nothing.
  const connected = useLiveFeedStore((state) => state.connected);
  const viewing = useLiveFeedStore((state) => state.viewing);
  const saidTable = useRef(false);
  useEffect(() => {
    if (!connected) {
      saidTable.current = false;
      return;
    }
    if (viewing === null && !saidTable.current) return;
    const frame = viewingFrame(viewing);
    sendMessage(frame);
    saidTable.current = viewing !== null;
    if (viewing === null) return;
    const beat = window.setInterval(() => sendMessage(frame), TABLE_HEARTBEAT_MS);
    return () => window.clearInterval(beat);
  }, [connected, viewing, sendMessage]);

  useEffect(() => {
    if (!activeOrgId || !accessToken) return;
    // A refreshed token reruns this and keeps the open socket, which does not
    // open again: without this the feed would read as down until it dropped.
    if (connect()) setConnected(true);
    return () => {
      disconnect();
      setConnected(false);
    };
  }, [activeOrgId, accessToken, connect, disconnect, setConnected]);
}
