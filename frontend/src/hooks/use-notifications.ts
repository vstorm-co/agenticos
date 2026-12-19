"use client";

import { useMemo } from "react";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import { getErrorMessage } from "@/lib/api-error";
import {
  clearNotifications,
  dismissNotification,
  getUnreadNotificationCount,
  listNotifications,
  markAllNotificationsRead,
  markNotificationRead,
  type Notification,
  type NotificationPage,
  type UnreadCount,
} from "@/lib/notifications-api";
import { qk } from "@/lib/query-keys";

// A badge nobody is staring at does not need faster than a minute - the same
// interval `useBrandingNotice` picked for the same reason.
const UNREAD_COUNT_POLL_MS = 60_000;

// How many bounded windows one click will sweep. A ceiling rather than a
// `while`: the server bounds each sweep, and a client that loops until the
// server says stop is a client one very large inbox can keep busy.
const MAX_SWEEPS = 10;

/**
 * The bell's badge (#1598). Its own query, separate from the list below: it
 * has to stay live while the popover is closed, and the list only has to be
 * current once it is open.
 */
/**
 * The unread count, polled. `inBackground` keeps polling while the page is
 * hidden: the desktop app's console window closes to the tray hidden, and its
 * notifications and badge follow this count.
 */
export function useUnreadNotificationCount(enabled = true, inBackground = false): UnreadCount {
  const { data } = useQuery({
    queryKey: qk.notifications.unreadCount(),
    queryFn: getUnreadNotificationCount,
    enabled,
    refetchInterval: UNREAD_COUNT_POLL_MS,
    refetchIntervalInBackground: inBackground,
  });
  return data ?? EMPTY_UNREAD;
}

/** A stable identity, so a consumer's effects do not fire on every render. */
const EMPTY_UNREAD: UnreadCount = { count: 0, approximate: false };

/**
 * The badge after `removed` rows stopped being unread.
 *
 * `approximate` is carried through rather than cleared: what a bounded scan
 * could not see is still unseen after some of what it could see was marked, and
 * dropping the flag here would hide the sweep that reaches the rest until the
 * next poll (#1761).
 */
function countAfter(prev: UnreadCount | undefined, removed: number): UnreadCount {
  const before = prev ?? { count: removed, approximate: false };
  return { count: Math.max(0, before.count - removed), approximate: before.approximate };
}

type InboxCache = { pages: NotificationPage[]; pageParams: unknown[] };

interface UseNotificationInboxResult {
  notifications: Notification[];
  isLoading: boolean;
  error: string | null;
  hasMore: boolean;
  isLoadingMore: boolean;
  loadMore: () => void;
  refetch: () => void;
  markRead: (id: string) => Promise<void>;
  markAllRead: () => Promise<void>;
  /** Take one row out of the inbox for good. */
  dismiss: (id: string) => Promise<void>;
  /** Take everything currently listed out of it. */
  clearAll: () => Promise<void>;
}

/**
 * The bell's paginated list (#1598, Decision 2/7).
 *
 * `enabled` gates the fetch on the popover actually being open at least
 * once - the count above it is what a closed popover keeps current. A
 * mark-read patches this cache and the count's directly, the same
 * hand-rolled-mutation shape `useNotificationPreferences` uses, rather than
 * refetching either query for one row changing.
 */
export function useNotificationInbox(enabled: boolean): UseNotificationInboxResult {
  const tErrors = useTranslations("errors");
  const tNotifications = useTranslations("notifications");
  const queryClient = useQueryClient();

  const {
    data,
    isLoading,
    error: queryError,
    hasNextPage,
    isFetchingNextPage,
    fetchNextPage,
    refetch,
  } = useInfiniteQuery({
    queryKey: qk.notifications.inbox(),
    queryFn: ({ pageParam }: { pageParam: string | undefined }) => listNotifications(pageParam),
    enabled,
    // Toggling `enabled` back to true on reopen does not itself refetch under
    // the app's default staleTime (five minutes) - the docstring above's "only
    // has to be current once it is open" needs every open to actually ask,
    // not serve whatever page was cached the last time it was.
    staleTime: 0,
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (lastPage) => lastPage.next_cursor ?? undefined,
  });

  const notifications = useMemo(() => {
    const seen = new Set<string>();
    const flattened: Notification[] = [];
    for (const page of data?.pages ?? []) {
      for (const item of page.items) {
        if (!seen.has(item.id)) {
          seen.add(item.id);
          flattened.push(item);
        }
      }
    }
    return flattened;
  }, [data]);

  const error = queryError
    ? getErrorMessage(queryError, tErrors, tNotifications("failedLoad"))
    : null;

  const patchItems = (readAt: string, matches: (item: Notification) => boolean) => {
    queryClient.setQueryData<InboxCache>(qk.notifications.inbox(), (prev) =>
      prev
        ? {
            ...prev,
            pages: prev.pages.map((page) => ({
              ...page,
              items: page.items.map((item) =>
                matches(item) ? { ...item, read_at: readAt } : item,
              ),
            })),
          }
        : prev,
    );
  };

  const markRead = async (id: string) => {
    const updated = await markNotificationRead(id);
    // The count polls every minute in the background; a poll already in
    // flight when this write lands would otherwise resolve after it and
    // replace the decremented count with the pre-write one it read - the
    // same race `useNotificationPreferences.setPreference` cancels for.
    await queryClient.cancelQueries({ queryKey: qk.notifications.inbox() });
    await queryClient.cancelQueries({ queryKey: qk.notifications.unreadCount() });
    // A rapid double-click can call this twice for the same row before the
    // first call's patch below lands - `NotificationRow`'s own `unread` gate
    // reads this same cache, which has not moved yet. Read the cache fresh
    // from the client rather than the `data` this closure captured at its
    // own render: two concurrent calls share that render, so a snapshot
    // taken once would have both see the same pre-patch value regardless of
    // which one's write actually lands first. Only the transition from
    // unread to read should ever decrement the badge.
    const cached = queryClient.getQueryData<InboxCache>(qk.notifications.inbox());
    const wasUnread = cached?.pages.some((page) =>
      page.items.some((item) => item.id === id && item.read_at === null),
    );
    patchItems(updated.read_at ?? new Date().toISOString(), (item) => item.id === id);
    if (wasUnread) {
      queryClient.setQueryData<UnreadCount>(qk.notifications.unreadCount(), (prev) =>
        countAfter(prev, 1),
      );
    }
  };

  const markAllRead = async () => {
    // One sweep per bounded window, following the cursor the last one answered
    // with. A window can be entirely rows the read-time gate hides - a
    // recipient demoted out of an audience - and those are never marked on
    // their behalf, so without the cursor the next sweep would re-read the
    // same prefix and the button would never reach the rows behind it.
    let marked = 0;
    let cursor: string | undefined;
    for (let sweep = 0; sweep < MAX_SWEEPS; sweep++) {
      const result = await markAllNotificationsRead(cursor);
      marked += result.marked;
      if (!result.remaining || result.next_cursor === null) break;
      cursor = result.next_cursor;
    }
    await queryClient.cancelQueries({ queryKey: qk.notifications.inbox() });
    await queryClient.cancelQueries({ queryKey: qk.notifications.unreadCount() });
    patchItems(new Date().toISOString(), (item) => item.read_at === null);
    // Optimistic first, so the badge moves with the click. Not a bare `0`:
    // the write path bounds how far one call scans (`_UNREAD_SCAN_LIMIT`), so
    // a backlog past that bound leaves some rows genuinely still unread -
    // `marked` is what the server actually did, where `0` would claim it
    // cleared a badge it only partly worked through.
    queryClient.setQueryData<UnreadCount>(qk.notifications.unreadCount(), (prev) =>
      countAfter(prev, marked),
    );
    // Then ask, because the subtraction cannot be right past the bound either:
    // `unread_count` stops at the same one, so an inbox with more than that
    // reads the bound, marks the bound and subtracts to zero while older rows
    // are still unread - hiding the button that would clear them until the
    // next minute-long poll. The refetch is what distinguishes an emptied
    // inbox from a truncated one, and the response now says which it was
    // (`remaining`, `approximate`) for a client that wants to know without
    // asking again.
    await queryClient.invalidateQueries({ queryKey: qk.notifications.unreadCount() });
  };

  const dismiss = async (id: string) => {
    await dismissNotification(id);
    await queryClient.cancelQueries({ queryKey: qk.notifications.inbox() });
    await queryClient.cancelQueries({ queryKey: qk.notifications.unreadCount() });
    // Same read-the-cache-fresh rule `markRead` explains above, for the same
    // race: two clicks on the same row share one render, so a snapshot taken
    // at render time has both see it unread and decrement the badge twice.
    const cached = queryClient.getQueryData<InboxCache>(qk.notifications.inbox());
    const wasUnread = cached?.pages.some((page) =>
      page.items.some((item) => item.id === id && item.read_at === null),
    );
    queryClient.setQueryData<InboxCache>(qk.notifications.inbox(), (prev) =>
      prev
        ? {
            ...prev,
            pages: prev.pages.map((page) => ({
              ...page,
              items: page.items.filter((item) => item.id !== id),
            })),
          }
        : prev,
    );
    // A dismissed row is read as well as gone - the server marks it so, and a
    // badge still counting a row nobody can reach is a badge that cannot be
    // cleared.
    if (wasUnread) {
      queryClient.setQueryData<UnreadCount>(qk.notifications.unreadCount(), (prev) =>
        countAfter(prev, 1),
      );
    }
  };

  const clearAll = async () => {
    await clearNotifications();
    await queryClient.cancelQueries({ queryKey: qk.notifications.inbox() });
    await queryClient.cancelQueries({ queryKey: qk.notifications.unreadCount() });
    // Every page, not just the first: the panel may have paged back through
    // several, and the sweep took all of them.
    queryClient.setQueryData<InboxCache>(qk.notifications.inbox(), (prev) =>
      prev ? { ...prev, pages: prev.pages.map((page) => ({ ...page, items: [] })) } : prev,
    );
    queryClient.setQueryData<UnreadCount>(qk.notifications.unreadCount(), EMPTY_UNREAD);
    // Then ask, because the sweep is capped: an inbox longer than the cap is
    // partly cleared, and the refetch is what distinguishes that from an empty
    // one. Same bargain `markAllRead` makes with its own cap.
    await queryClient.invalidateQueries({ queryKey: qk.notifications.inbox() });
    await queryClient.invalidateQueries({ queryKey: qk.notifications.unreadCount() });
  };

  return {
    notifications,
    isLoading,
    error,
    hasMore: hasNextPage ?? false,
    isLoadingMore: isFetchingNextPage,
    loadMore: () => void fetchNextPage(),
    refetch: () => void refetch(),
    markRead,
    markAllRead,
    dismiss,
    clearAll,
  };
}
