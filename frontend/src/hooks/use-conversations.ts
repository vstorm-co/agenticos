"use client";

import { useWorkOnStore } from "@/stores/work-on-store";
import { useCallback, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import { UNDO_MS } from "@/hooks/use-deferred-delete";
import { useRoomsEnabled, useTenantGuard, useTenantId } from "@/hooks/use-organizations";
import { apiClient } from "@/lib/api-client";
import { invalidateSoon } from "@/lib/coalesced-invalidation";
import { readConversation, readThrough } from "@/lib/offline/device-cache";
import { qk } from "@/lib/query-keys";
import type { MobilePushPreferences } from "@/lib/mobile/notifications";
import { useConversationPendingStore } from "@/stores/conversation-pending-store";
import { setUrlParam } from "@/lib/utils";
import {
  useAgentSelectionStore,
  useAuthStore,
  useConversationStore,
  useChatStore,
  useInChatScope,
  useLiveFeedStore,
  useOrgStore,
  useWorkingStore,
} from "@/stores";
import type {
  Conversation,
  ConversationListResponse,
  ConversationMessagesResponse,
  WorkStatus,
} from "@/types";

/** Own and shared list windows hold the same row shape, unlike metadata and share grants. */
function isConversationList(key: QueryKey): boolean {
  return [qk.conversations.list(), qk.conversationShares.sharedLists()].some((prefix) =>
    prefix.every((part, index) => key[index] === part),
  );
}

/**
 * One chain of pending stars per reader, tenant and conversation, so two clicks
 * on the same star cannot land out of order.
 *
 * The POST and the DELETE are separate requests and nothing made the second wait
 * for the first, so a double click could have the DELETE answered first and the
 * POST commit after it - leaving the thread starred while the screen said
 * otherwise, with no further click to reconcile them (#1254). The optimistic
 * patch still happens at once; only the request is queued, so the star is as
 * instant as it was.
 *
 * Module scope rather than a ref, because what is being ordered is requests in
 * flight in this tab and a request does not stop when the sidebar unmounts. Two
 * components reading this hook are two refs, and navigating away from the chat
 * and back is a third - each of which would send its click without waiting for
 * a pending one it cannot see. An entry is removed when its chain drains.
 *
 * The account and the organization are in the key because ordering is only owed
 * *within* one reader's view of one thread. A request that hangs is a request
 * that never drains, so a shared key would leave the next account - or the same
 * person after a switch - queued behind a promise that will not settle, on a
 * conversation they can genuinely see.
 */
const favouriteChains = new Map<string, Promise<void>>();

/** Who, where, and which thread - see `favouriteChains`. */
const chainKey = (id: string, account: string | undefined, organization: string | null) =>
  `${account ?? "-"}:${organization ?? "-"}:${id}`;

interface CreateConversationResponse {
  id: string;
  title?: string;
  created_at: string;
  updated_at: string;
  is_archived: boolean;
  project_id?: string | null;
}

const PAGE_SIZE = 30;
const MESSAGE_PAGE_SIZE = 100;
const transcriptPath = (id: string, before?: string) => {
  const params = new URLSearchParams({ latest: "true", limit: String(MESSAGE_PAGE_SIZE + 1) });
  if (before) params.set("before", before);
  return `/conversations/${encodeURIComponent(id)}/messages?${params}`;
};
const transcriptPage = (response: ConversationMessagesResponse) => ({
  items: response.items.slice(-MESSAGE_PAGE_SIZE),
  hasEarlier: response.items.length > MESSAGE_PAGE_SIZE,
});

/** Which threads a listing is about. `all` is both, and the default. */
export type ConversationView = "active" | "archived" | "all";

/** The columns `GET /conversations` will sort by. Anything else is a 422. */
export type ConversationSortKey = "title" | "created_at" | "updated_at";

export type ConversationSortDir = "asc" | "desc";

export interface ConversationQuery {
  view: ConversationView;
  /** Matched against the title, on the server. Empty means no search. */
  search: string;
  /** Threads this agent *answered in* - see the route's docstring for why that
   * is not the same as threads it owns. */
  agentId: string | null;
  sortBy: ConversationSortKey;
  sortDir: ConversationSortDir;
  /** Leave out conversations an API key's runs opened (#2122). */
  hideApi: boolean;
  projectScope: "include" | "only" | "exclude";
  favouritesFirst: boolean;
  /** One work status, or `none` for chats without one; null for every chat (#3745). */
  workStatus: WorkStatus | "none" | null;
}

const DEFAULT_QUERY: ConversationQuery = {
  view: "all",
  search: "",
  agentId: null,
  sortBy: "updated_at",
  sortDir: "desc",
  hideApi: false,
  projectScope: "include",
  favouritesFirst: true,
  workStatus: null,
};

/**
 * The last page fetched, and which listing it was a page of.
 *
 * The second half is the load-bearing one: "was the last page full" is only an
 * answer about the list it was measured on, and switching filters puts a
 * different list on screen.
 */
interface LastPage {
  params: string;
  more: boolean;
}

/**
 * The query string one listing is fetched with, which is also its cache key.
 *
 * One expression for both so they cannot disagree: a key that omits a filter
 * the request carries is two lists sharing a cache entry, which reads as the
 * search box answering with the previous search's rows.
 */
function listParams(query: ConversationQuery): string {
  const params = new URLSearchParams({
    limit: String(PAGE_SIZE),
    sort_by: query.sortBy,
    sort_dir: query.sortDir,
  });
  if (query.view === "all") params.set("include_archived", "true");
  if (query.view === "archived") params.set("archived_only", "true");
  if (query.search.trim()) params.set("search", query.search.trim());
  if (query.agentId) params.set("agent_id", query.agentId);
  if (query.projectScope !== "include") params.set("project_scope", query.projectScope);
  if (!query.favouritesFirst) params.set("favourites_first", "false");
  if (query.hideApi) params.set("hide_api", "true");
  if (query.workStatus) params.set("work_status", query.workStatus);
  return params.toString();
}

/** What a transcript read answers when the conversation is gone, not the caller's, or no id at all. */
const UNREADABLE: ReadonlySet<number> = new Set([403, 404, 422]);

/** A sidebar page can contain nothing but archived threads, API runs or older favourites. */
export function useWidgetConversations(
  userId: string | undefined,
  prefs: MobilePushPreferences | undefined,
) {
  const org = useOrgStore((s) => s.activeOrgId);
  const generation = useAuthStore((s) => s.sessionGeneration);
  const enabled = !!userId && prefs?.hide_previews === false;
  const muted = prefs?.muted_conversations ?? [];
  const { data, isError } = useQuery<ConversationListResponse>({
    queryKey: qk.conversations.widget(org, userId, generation, muted),
    enabled,
    gcTime: 0,
    retry: false,
    queryFn: async ({ signal }) => {
      const params = listParams({
        ...DEFAULT_QUERY,
        view: "active",
        hideApi: true,
        favouritesFirst: false,
      });
      const hidden = new Set(muted);
      const items: Conversation[] = [];
      // Only a page full of muted rows warrants another read. Bound the total
      // work by the preference list, even if the server repeats a page.
      let skip = 0;
      do {
        const page = await apiClient.get<ConversationListResponse>(
          `/conversations?${params}&skip=${skip}`,
          { signal, organizationId: org },
        );
        items.push(...page.items.filter((row) => !hidden.has(row.id)));
        skip += page.items.length;
        if (page.items.length < PAGE_SIZE || skip >= page.total) break;
      } while (items.length < 2 && skip < hidden.size + 2);
      return { items, total: items.length };
    },
  });
  return enabled && !isError ? data?.items : undefined;
}

export function useConversations(query: Partial<ConversationQuery> = {}, enabled = true) {
  const roomsEnabled = useRoomsEnabled();
  const tErrors = useTranslations("errors");
  const t = useTranslations("chat");
  const queryClient = useQueryClient();
  const {
    view,
    search,
    agentId,
    sortBy,
    sortDir,
    hideApi,
    projectScope,
    favouritesFirst,
    workStatus,
  } = {
    ...DEFAULT_QUERY,
    ...query,
  };
  // Memoized on the five values rather than on the object they arrive in: a
  // caller building that object inline hands over a new reference every render,
  // and `listKey` is a dependency of half the callbacks below - one of which
  // the sidebar runs from an effect keyed on its identity.
  const params = useMemo(
    () =>
      listParams({
        view,
        search,
        agentId,
        sortBy,
        sortDir,
        hideApi,
        projectScope,
        favouritesFirst,
        workStatus,
      }),
    [view, search, agentId, sortBy, sortDir, hideApi, projectScope, favouritesFirst, workStatus],
  );
  const listKey = useMemo(() => qk.conversations.list(params), [params]);
  const {
    currentConversationId,
    currentMessages,
    hasEarlierMessages,
    isLoading: selectLoading,
    error,
    setCurrentConversationId,
    setCurrentMessages,
    setLoading,
    setError,
  } = useConversationStore();
  const { clearMessages } = useChatStore();
  const handedOff = useWorkingStore((state) => state.handedOff);
  // The scope's own stores, for reads made in a callback rather than a render.
  const conversationApi = useConversationStore.useApi();
  const selectionApi = useAgentSelectionStore.useApi();
  const scoped = useInChatScope();
  const tenant = useTenantId();
  const stillSameTenant = useTenantGuard();
  // State, not a ref, because it is returned. Reading a ref to build the return
  // value hands whoever asked a value React will never re-render them for - a
  // "load more" control driven by it would stay on screen after the last page
  // arrived. No consumer reads it today; the hook offers it, so it has to be
  // true when one does. The ref stays beside it for the guard in
  // `fetchMoreConversations`, which runs outside render and must see the newest
  // value synchronously.
  const [lastPage, setLastPage] = useState<LastPage | null>(null);
  const lastPageRef = useRef<LastPage | null>(null);

  const rememberHasMore = useCallback(
    (more: boolean) => {
      const measured: LastPage = { params, more };
      lastPageRef.current = measured;
      setLastPage(measured);
    },
    [params],
  );
  // Tracks the in-flight message fetch so a rapid conversation switch can abort
  // the previous request - otherwise a slower earlier fetch could resolve last
  // and overwrite the messages of the conversation the user actually selected.
  const messagesAbortRef = useRef<AbortController | null>(null);
  // Which re-read is the latest; an older one answering after it is dropped.
  const rereadRef = useRef(0);
  const readTickets = useRef(new Map<string, number>());

  /**
   * Whether the account the caller started as is still the one signed in.
   *
   * Emptying the stores when a session ends does not stop a request that was
   * already in flight: it resolves afterwards and writes the previous account's
   * messages into the chat the next one is looking at. The abort controller
   * above only settles races between two selects by the same person.
   */
  const stillSameAccount = (startedAs: string | undefined) =>
    useAuthStore.getState().user?.id === startedAs;

  // React Query owns the list: cached across navigations, deduped, no refetch
  // storms (this replaces the old manual fetch + session-singleton guard).
  // The server does the narrowing - see `listParams` - so what comes back is
  // one page of one list, and `total` counts that same list rather than the
  // deployment.
  //
  // In the apps a listing without a search is kept on the device, and read from
  // there when the server cannot be reached (#2097) - so the query runs offline
  // too, rather than waiting for a network to try.
  const { data, isLoading: listLoading } = useQuery({
    queryKey: listKey,
    enabled,
    queryFn: async () => {
      const ask = () => apiClient.get<ConversationListResponse>(`/conversations?${params}`);
      const response = search.trim() ? await ask() : await readThrough(`list:${params}`, ask);
      rememberHasMore(response.items.length >= PAGE_SIZE);
      return response;
    },
    networkMode: "offlineFirst",
    // While a thread on the page is at work, ask again every few seconds, so its
    // row stops saying so when the run ends - a routine's, or another tab's, as
    // well as this one's. A thread this tab handed off counts too: the listing
    // has to catch up with it before it can say anything about it.
    // While the live-update socket is up it announces the run ending, so the poll
    // is only the safety net for what it does not announce (#2219).
    refetchInterval: (query) =>
      query.state.data?.items.some((conversation) => conversation.running_since) ||
      Object.keys(handedOff).length > 0
        ? useLiveFeedStore.getState().connected
          ? RUNNING_POLL_LIVE_MS
          : RUNNING_POLL_MS
        : false,
  });
  // A chat deleted here stays out of every list while its Undo window is open.
  const deleting = useConversationPendingStore((state) => state.deleting);
  const conversations = useMemo(
    () => (data?.items ?? []).filter((conversation) => !deleting[conversation.id]),
    [data, deleting],
  );
  const total = data?.total ?? 0;

  // Derived, and only from a measurement of *this* list. A bare flag reset when
  // the filters move would need either a write during render or an effect, and
  // the lint rules refuse both; recording which list the last page belonged to
  // says the same thing without a side effect, and says it about the one case
  // that actually needs saying. A cached list answers from the cache without
  // running the query function above, so nothing would measure it - and a
  // search typed after scrolling to the bottom of the previous list would
  // otherwise start out believing it had already reached the end, leaving the
  // scroll handler unable to ask for page two.
  const hasMore = lastPage?.params === params ? lastPage.more : true;

  // `isLoading` historically reflected both the list fetch and the
  // select-messages fetch; preserve that union.
  const isLoading = listLoading || selectLoading;

  /**
   * Append to the cached page, unless there is no longer a page to append to.
   *
   * `setQueryData` *creates* a key that is not there, so returning `prev`
   * untouched is what stops a page arriving late from resurrecting a list that
   * has since been dropped. Signing out clears the whole cache
   * (`use-auth.ts`) and switching organization removes every query
   * (`use-active-organization.ts`) - and the second of those is the same
   * account, so the caller's own account check cannot see it. Without this the
   * previous organization's conversations reappear in the new one's sidebar,
   * under a key nothing else will refetch.
   *
   * The only writer. What a mutation does to this list is no longer something
   * the client can work out: which lists a thread belongs to is now the
   * server's answer, and a patched row that no longer matches the filter it is
   * sitting under would stay on screen claiming otherwise. So mutations
   * invalidate - see `invalidateLists` - and this writes only the page the
   * scroll asked for.
   */
  const appendPage = useCallback(
    (page: Conversation[]) => {
      queryClient.setQueryData<ConversationListResponse>(listKey, (prev) => {
        if (!prev) return prev;
        // Deduped in case a refetch raced with the append.
        const seen = new Set(prev.items.map((c) => c.id));
        return { ...prev, items: [...prev.items, ...page.filter((c) => !seen.has(c.id))] };
      });
    },
    [queryClient, listKey],
  );

  /**
   * Every conversation listing, not only the one on screen.
   *
   * Archiving a thread moves it between two of them and changes the total on
   * both; renaming one can take it out of a search it currently matches. The
   * lists nobody is looking at are the ones that would otherwise still be
   * holding it when somebody switches tab.
   */
  const invalidateLists = useCallback(
    () => invalidateSoon(queryClient, qk.conversations.list()),
    [queryClient],
  );
  const invalidateConversation = useCallback(
    async (id: string) => {
      await Promise.all([
        invalidateLists(),
        invalidateSoon(queryClient, qk.conversationShares.access(id, tenant)),
      ]);
    },
    [invalidateLists, queryClient, tenant],
  );

  const fetchConversations = useCallback(
    async (signal?: AbortSignal) => {
      if (signal?.aborted) return;
      const startedAs = useAuthStore.getState().user?.id;
      const startedIn = tenant;
      const stillCurrent = () =>
        !signal?.aborted && stillSameAccount(startedAs) && stillSameTenant(startedIn);
      // The list query auto-fetches and dedupes; force a fresh pull here to keep
      // the previous explicit-refresh semantics (e.g. after a new conversation is
      // created over WS).
      // URL ?id= param always takes priority: select that conversation and load
      // its messages if it isn't already the current one. Read before the wait
      // below: the address this call was made for, and a caller that does not
      // await it - a mount effect - may be gone, with its window, when it resumes.
      // A scoped chat owns no part of the address: `?id=` is the main chat's thread.
      const urlId = scoped ? null : new URLSearchParams(window.location.search).get("id");
      const stillAddressed = () =>
        scoped || new URLSearchParams(window.location.search).get("id") === urlId;
      // The transcript does not depend on the sidebar page. Start both reads together.
      const openAddress = async () => {
        if (!stillCurrent() || !stillAddressed()) return;
        if (urlId && conversationApi.getState().currentConversationId !== urlId) {
          const selectedBefore = conversationApi.getState().currentConversationId;
          const stillSelected = () =>
            conversationApi.getState().currentConversationId === selectedBefore;
          try {
            const fetch = () =>
              apiClient.get<ConversationMessagesResponse>(transcriptPath(urlId), { signal });
            const msgs = await readConversation(urlId, fetch, roomsEnabled, tenant);
            if (!stillCurrent() || !stillAddressed() || !stillSelected()) return;
            clearMessages();
            setCurrentConversationId(urlId);
            const page = transcriptPage(msgs);
            setCurrentMessages(page.items, msgs.cost, page.hasEarlier);
          } catch (error) {
            // The failure belongs to whoever asked. A refusal answering after
            // somebody else has signed in says nothing about the conversation they
            // are looking at, and clearing the id would close it under them.
            if (!stillCurrent() || !stillAddressed() || !stillSelected()) return;
            // Only a refusal says the conversation is gone or not theirs. A request
            // that failed or timed out says nothing about it: dropping the address
            // then lost the link somebody followed and left them on an empty chat.
            if (!(error instanceof ApiError && UNREADABLE.has(error.status))) {
              setError(getErrorMessage(error, tErrors, t("failedFetchMessages")));
              return;
            }
            // The rejected address must not keep the page in its opening state.
            const address = new URL(window.location.href);
            address.searchParams.delete("id");
            window.history.replaceState(window.history.state, "", address);
            // Not accessible (deleted, no permission) - clear the stale id
            clearMessages();
            setCurrentMessages([]);
            setCurrentConversationId(null);
          }
        }
      };
      await Promise.all([invalidateLists(), openAddress()]);
    },
    [
      invalidateLists,
      setCurrentConversationId,
      setCurrentMessages,
      clearMessages,
      conversationApi,
      scoped,
      tenant,
      roomsEnabled,
      stillSameTenant,
      setError,
      t,
      tErrors,
    ],
  );

  const loadingMoreRef = useRef(false);

  const fetchMoreConversations = useCallback(async () => {
    if (loadingMoreRef.current) return;
    // The ref rather than `hasMore`, so a scroll landing in the same tick as the
    // page that ended the list still sees that it ended - and measured against
    // the list being asked about, for the reason `hasMore` is derived that way.
    const measured = lastPageRef.current;
    if (measured?.params === params && !measured.more) return;
    loadingMoreRef.current = true;
    const startedAs = useAuthStore.getState().user?.id;
    const current = queryClient.getQueryData<ConversationListResponse>(listKey)?.items ?? [];
    try {
      const response = await apiClient.get<ConversationListResponse>(
        `/conversations?${params}&skip=${current.length}`,
      );
      // Both writes below belong to the account that asked. `appendPage` is
      // safe on its own once the cache has been cleared, but `rememberHasMore`
      // is not - it would answer the new account's sidebar with the previous
      // one's pagination.
      if (!stillSameAccount(startedAs)) return;
      if (response.items.length > 0) {
        appendPage(response.items);
      }
      rememberHasMore(response.items.length >= PAGE_SIZE);
    } catch {
    } finally {
      loadingMoreRef.current = false;
    }
  }, [queryClient, listKey, params, appendPage, rememberHasMore]);

  const createConversation = useCallback(
    async (
      title?: string,
      options?: { projectId?: string | null },
    ): Promise<Conversation | null> => {
      setLoading(true);
      setError(null);
      try {
        const response = await apiClient.post<CreateConversationResponse>("/conversations", {
          title,
          ...(options?.projectId ? { project_id: options.projectId } : {}),
        });
        await invalidateLists();
        return {
          id: response.id,
          title: response.title,
          created_at: response.created_at,
          updated_at: response.updated_at,
          is_archived: response.is_archived,
          ...(response.project_id === undefined ? {} : { project_id: response.project_id }),
        };
      } catch (err) {
        const message = getErrorMessage(err, tErrors, t("failedCreateConversation"));
        setError(message);
        return null;
      } finally {
        setLoading(false);
      }
    },
    [invalidateLists, setLoading, setError, t, tErrors],
  );

  const selectConversation = useCallback(
    async (id: string) => {
      // Abort any previous in-flight message fetch so an earlier, slower request
      // can't resolve after this one and show the wrong messages.
      messagesAbortRef.current?.abort();
      const controller = new AbortController();
      messagesAbortRef.current = controller;
      const startedAs = useAuthStore.getState().user?.id;
      const startedOrg = useOrgStore.getState().activeOrgId;
      const stillSelected = () =>
        !controller.signal.aborted &&
        stillSameAccount(startedAs) &&
        useOrgStore.getState().activeOrgId === startedOrg &&
        stillSameTenant(tenant) &&
        conversationApi.getState().currentConversationId === id;

      setCurrentConversationId(id);
      clearMessages();
      setCurrentMessages([]);
      if (!scoped) setUrlParam("id", id);
      setLoading(true);
      setError(null);
      try {
        const response = await readConversation(
          id,
          () =>
            apiClient.get<ConversationMessagesResponse>(transcriptPath(id), {
              signal: controller.signal,
            }),
          roomsEnabled,
          tenant,
        );
        // Guard against a superseded request resolving after a newer select.
        if (!stillSelected()) return;
        const page = transcriptPage(response);
        setCurrentMessages(page.items, response.cost, page.hasEarlier);
      } catch (err) {
        // Ignore aborted/superseded requests - they're expected on rapid switch.
        if (
          controller.signal.aborted ||
          (err instanceof DOMException && err.name === "AbortError") ||
          // As above: one account's failure is not the next one's error banner.
          !stillSelected()
        ) {
          return;
        }
        const message = getErrorMessage(err, tErrors, t("failedFetchMessages"));
        setError(message);
      } finally {
        // Only the most recent request owns the loading flag.
        if (messagesAbortRef.current === controller) {
          setLoading(false);
          messagesAbortRef.current = null;
        }
      }
    },
    [
      setCurrentConversationId,
      clearMessages,
      setCurrentMessages,
      setLoading,
      setError,
      t,
      tErrors,
      scoped,
      tenant,
      roomsEnabled,
      stillSameTenant,
      conversationApi,
    ],
  );

  /**
   * Read the open conversation's messages again in place - nothing cleared, no
   * loading flag, so the transcript and its scroll stay put - for turns written
   * while it is on screen: a voice call's, as each is saved (#54). An answer for
   * a conversation no longer open, or older than the latest re-read, is dropped.
   */
  const rereadConversation = useCallback(
    async (id: string) => {
      const ticket = ++rereadRef.current;
      const startedAs = useAuthStore.getState().user?.id;
      const startedOrg = useOrgStore.getState().activeOrgId;
      let response: ConversationMessagesResponse;
      try {
        response = await readConversation(
          id,
          () => apiClient.get<ConversationMessagesResponse>(transcriptPath(id)),
          roomsEnabled,
          tenant,
        );
      } catch {
        // Keep the transcript. A manual check reports the failure and offers another try.
        return false;
      }
      if (
        ticket !== rereadRef.current ||
        conversationApi.getState().currentConversationId !== id ||
        useOrgStore.getState().activeOrgId !== startedOrg ||
        !stillSameTenant(tenant) ||
        !stillSameAccount(startedAs)
      ) {
        return;
      }
      const page = transcriptPage(response);
      const previous = conversationApi.getState();
      const first = previous.currentMessages[0];
      const keepsEarlier =
        first !== undefined && !page.items.some((message) => message.id === first.id);
      // More came than one page holds: beside the old rows it would hide a gap that
      // no paging back fills, so the newest page stands alone and pages back itself.
      const known = new Set(previous.currentMessages.map((message) => message.id));
      if (keepsEarlier && page.hasEarlier && !page.items.some((message) => known.has(message.id))) {
        setCurrentMessages(page.items, response.cost, true);
        return true;
      }
      const merged = [
        ...new Map(
          [...previous.currentMessages, ...page.items].map((message) => [message.id, message]),
        ).values(),
      ];
      setCurrentMessages(
        merged,
        response.cost,
        keepsEarlier ? previous.hasEarlierMessages : page.hasEarlier,
      );
      return true;
    },
    [setCurrentMessages, conversationApi, tenant, roomsEnabled, stillSameTenant],
  );

  const [isLoadingEarlier, setLoadingEarlier] = useState(false);
  const earlierRequest = useRef(false);
  const loadEarlierMessages = useCallback(async () => {
    const selected = conversationApi.getState();
    const id = selected.currentConversationId;
    const first = selected.currentMessages[0];
    if (!id || !first || !selected.hasEarlierMessages || earlierRequest.current) return;
    const account = useAuthStore.getState().user?.id;
    const organization = useOrgStore.getState().activeOrgId;
    const stillSelected = () =>
      stillSameAccount(account) &&
      stillSameTenant(tenant) &&
      useOrgStore.getState().activeOrgId === organization &&
      conversationApi.getState().currentConversationId === id;
    earlierRequest.current = true;
    setLoadingEarlier(true);
    try {
      const response = await apiClient.get<ConversationMessagesResponse>(
        transcriptPath(id, first.id),
      );
      if (!stillSelected()) return;
      const page = transcriptPage(response);
      const previous = conversationApi.getState();
      const merged = [
        ...new Map(
          [...page.items, ...previous.currentMessages].map((message) => [message.id, message]),
        ).values(),
      ];
      setCurrentMessages(merged, previous.currentCost, page.hasEarlier);
      setError(null);
    } catch (error) {
      if (stillSelected()) {
        const message = getErrorMessage(error, tErrors, t("failedFetchMessages"));
        setError(message);
        toast.error(message);
      }
    } finally {
      earlierRequest.current = false;
      setLoadingEarlier(false);
    }
  }, [conversationApi, setCurrentMessages, setError, tenant, stillSameTenant, t, tErrors]);

  const unarchiveConversation = useCallback(
    async (id: string) => {
      try {
        await apiClient.patch(`/conversations/${id}`, { is_archived: false });
        await invalidateConversation(id);
        toast.success(t("conversationRestored"));
      } catch (err) {
        const message = getErrorMessage(err, tErrors, t("failedRestoreConversation"));
        setError(message);
        toast.error(message);
      }
    },
    [invalidateConversation, setError, t, tErrors],
  );

  const archiveConversation = useCallback(
    async (id: string) => {
      try {
        await apiClient.patch(`/conversations/${id}`, { is_archived: true });
        await invalidateConversation(id);
        // Archiving is already reversible, so Undo is simply the restore.
        toast.success(t("archivedToast"), {
          duration: UNDO_MS,
          action: { label: t("undo"), onClick: () => void unarchiveConversation(id) },
        });
      } catch (err) {
        const message = getErrorMessage(err, tErrors, t("failedArchiveConversation"));
        setError(message);
        toast.error(message);
      }
    },
    [invalidateConversation, unarchiveConversation, setError, t, tErrors],
  );

  /**
   * Fork one of the caller's conversations at an answer, and open the fork (#2762).
   *
   * The server copies the history up to and including `messageId` into a new
   * conversation of the caller's own; the original is left as it was.
   */
  const forkConversation = useCallback(
    async (conversationId: string, messageId: string): Promise<Conversation | null> => {
      const startedAs = useAuthStore.getState().user?.id;
      const startedIn = useOrgStore.getState().activeOrgId;
      const startedAt = useConversationStore.getState().currentConversationId;
      const sameReader = () =>
        stillSameAccount(startedAs) && useOrgStore.getState().activeOrgId === startedIn;
      try {
        const fork = await apiClient.post<Conversation>(`/conversations/${conversationId}/fork`, {
          message_id: messageId,
        });
        if (!sameReader()) return null;
        await invalidateLists();
        if (!sameReader()) return null;
        if (useConversationStore.getState().currentConversationId === startedAt) {
          await selectConversation(fork.id);
        }
        if (!sameReader()) return null;
        toast.success(t("forkedToast"));
        return fork;
      } catch (err) {
        if (sameReader()) toast.error(getErrorMessage(err, tErrors, t("failedForkConversation")));
        return null;
      }
    },
    [invalidateLists, selectConversation, t, tErrors],
  );

  /**
   * Flip one row's star everywhere it is cached, without refetching.
   *
   * The exception to "mutations invalidate, they do not patch" above, and the
   * boundary is exact: which list a thread belongs to is the server's answer
   * and stays so, but whether *this reader* starred it is a fact about the row
   * that the client just decided. Patching it is what makes the click
   * instant; the reordering still comes from the server (#929).
   */
  const patchFavourite = useCallback(
    (id: string, favourite: boolean, orgId: string | null) => {
      queryClient.setQueriesData<ConversationListResponse>(
        { predicate: (query) => isConversationList(query.queryKey) },
        (prev) =>
          prev === undefined
            ? prev
            : {
                ...prev,
                items: prev.items.map((item) =>
                  item.id === id ? { ...item, is_favourite: favourite } : item,
                ),
              },
      );
      queryClient.setQueryData<Conversation>(
        qk.conversationShares.access(id, orgId),
        (prev) => prev && { ...prev, is_favourite: favourite },
      );
    },
    [queryClient],
  );

  const patchUnread = useCallback(
    (id: string, unread: boolean) => {
      queryClient.setQueriesData<ConversationListResponse>(
        { predicate: (query) => isConversationList(query.queryKey) },
        (prev) =>
          prev === undefined
            ? prev
            : {
                ...prev,
                items: prev.items.map((item) => (item.id === id ? { ...item, unread } : item)),
              },
      );
    },
    [queryClient],
  );

  /** Mark the open thread read without letting an older list or failed write revive its badge.
   * `through` are the last messages shown, so one that lands meanwhile stays unread. */
  const markRead = useCallback(
    async (id: string, through?: string[]) => {
      const ticket = (readTickets.current.get(id) ?? 0) + 1;
      readTickets.current.set(id, ticket);
      const account = useAuthStore.getState().user?.id;
      const organization = tenant;
      await queryClient.cancelQueries({
        // An initial fetch is also where the open chat learns its agent and run
        // state. Cancelling it leaves the observer with neither data nor a retry.
        predicate: (query) => isConversationList(query.queryKey) && query.state.data !== undefined,
      });
      if (!stillSameAccount(account) || !stillSameTenant(organization)) return;
      const before = queryClient.getQueriesData<ConversationListResponse>({
        predicate: (query) => isConversationList(query.queryKey),
      });
      patchUnread(id, false);
      try {
        await apiClient.post(`/conversations/${id}/read`, through?.length ? { through } : {});
        // A refresh can start while the write is pending and still see the old
        // read marker. Discard it once the committed marker is acknowledged.
        if (
          readTickets.current.get(id) !== ticket ||
          !stillSameAccount(account) ||
          !stillSameTenant(organization)
        )
          return;
        invalidateSoon(queryClient, qk.projects.all());
        // A room's unread count lives on the rooms list, not this one (#3902).
        const org = useOrgStore.getState().activeOrgId;
        invalidateSoon(queryClient, qk.rooms.list(org));
        invalidateSoon(queryClient, qk.conversations.unreadCount(org));
        await queryClient.cancelQueries({
          predicate: (query) =>
            isConversationList(query.queryKey) && query.state.data !== undefined,
        });
        // Join any initial list still in flight before applying the committed
        // marker. Refetching with no cached data joins its existing promise.
        if (stillSameAccount(account) && stillSameTenant(organization)) {
          await queryClient.refetchQueries({
            type: "active",
            predicate: (query) =>
              isConversationList(query.queryKey) && query.state.data === undefined,
          });
        }
        if (
          readTickets.current.get(id) === ticket &&
          stillSameAccount(account) &&
          stillSameTenant(organization)
        )
          patchUnread(id, false);
      } catch {
        if (
          readTickets.current.get(id) !== ticket ||
          !stillSameAccount(account) ||
          !stillSameTenant(organization)
        )
          return;
        for (const [key, previous] of before) {
          const original = previous?.items.find((item) => item.id === id)?.unread;
          queryClient.setQueryData<ConversationListResponse>(key, (current) =>
            current === undefined
              ? current
              : {
                  ...current,
                  items: current.items.map((item) =>
                    item.id === id ? { ...item, unread: original } : item,
                  ),
                },
          );
        }
      }
    },
    [patchUnread, queryClient, tenant, stillSameTenant],
  );

  const setFavourite = useCallback(
    async (id: string, favourite: boolean) => {
      // The account this started as, for the same reason every other request
      // here captures one: a star refused after somebody else has signed in
      // would roll back *their* cached row and show them the previous
      // account's error.
      const startedAs = useAuthStore.getState().user?.id;
      // The organization too, for the same reason and one layer down:
      // `apiClient` stamps `X-Organization-Id` from the store when the request
      // is *sent*, so a click queued across a switch would be refused for a
      // conversation in the tenant it was made in - leaving the server on the
      // previous click's answer with nothing on screen saying so.
      const startedIn = useOrgStore.getState().activeOrgId;
      patchFavourite(id, favourite, startedIn);
      const chains = favouriteChains;
      const key = chainKey(id, startedAs, startedIn);
      let sent = false;
      const stillHere = () =>
        stillSameAccount(startedAs) && useOrgStore.getState().activeOrgId === startedIn;
      const send = async (): Promise<void> => {
        // Checked here as well as after, and this is the half that matters: a
        // click queued behind a slow request is sent with whatever cookies the
        // browser holds when its turn comes, so waiting out a sign-out would
        // have A's queued star land as B's on a thread they both can read. The
        // checks after the call only protect the cache.
        if (!stillHere()) return;
        try {
          if (favourite) await apiClient.post(`/conversations/${id}/favourite`, {});
          else await apiClient.delete(`/conversations/${id}/favourite`);
          sent = true;
        } catch (err) {
          if (!stillHere()) return;
          // Only the newest click owns the row's displayed state; rolling back
          // from an older one would undo a star the reader has since set.
          if (chains.get(key) === mine) patchFavourite(id, !favourite, startedIn);
          const message = getErrorMessage(err, tErrors, t("failedFavouriteConversation"));
          setError(message);
          toast.error(message);
        }
      };
      const mine = (chains.get(key) ?? Promise.resolve()).then(send);
      chains.set(key, mine);
      await mine;
      // Only the newest click refetches. A superseded one would answer with the
      // state its own request left behind - the server's star, while the reader
      // has since unstarred it - and patch that over the newer optimistic row.
      // The click that supersedes it invalidates when its own write lands.
      const newest = chains.get(key) === mine;
      if (newest) chains.delete(key);
      // Outside the chain: what has to be serialized is the write, and holding
      // the next click behind a refetch of the lists means a slow GET can leave
      // an unstar optimistic while the server keeps the star indefinitely.
      if (!sent || !newest || !stillHere()) return;
      // The band is an ordering the server applies, so the list is refetched to
      // move the row - the star itself is already right on screen.
      await Promise.all([
        invalidateConversation(id),
        invalidateSoon(queryClient, qk.conversationShares.sharedLists()),
      ]);
    },
    [patchFavourite, invalidateConversation, queryClient, setError, t, tErrors],
  );

  const hideDeleted = useConversationPendingStore((state) => state.hide);
  const unhideDeleted = useConversationPendingStore((state) => state.unhide);

  /**
   * Delete a chat, with a short window to take it back (#4567).
   *
   * Table records already work this way (#1960): the chat leaves every list and
   * the screen at once, and a notice offers **Undo**. Only when the window
   * closes is the delete sent, so Undo is simply not sending it. The request is
   * sent from a timer rather than a component, so leaving the page inside the
   * window still deletes what was asked. It is sent only if the same person is
   * still in the same organization; otherwise the chat is kept.
   */
  const deleteConversation = useCallback(
    (id: string) => {
      const startedAs = useAuthStore.getState().user?.id;
      const organizationId = useOrgStore.getState().activeOrgId;
      const sameReader = () =>
        stillSameAccount(startedAs) && useOrgStore.getState().activeOrgId === organizationId;
      const wasOpen = conversationApi.getState().currentConversationId === id;

      hideDeleted(id);
      // The open conversation goes off screen with it - its transcript, its id and
      // the `?id=` too. Leaving the address made every later list fetch and every
      // reload adopt the deleted id again, so the next message was sent to a
      // conversation that no longer exists.
      if (wasOpen) {
        clearMessages();
        setCurrentMessages([]);
        setCurrentConversationId(null);
        if (!scoped) setUrlParam("id", null);
      }

      // Back in the lists, and back on screen if it was open and nothing else
      // has been opened since.
      const bringBack = () => {
        unhideDeleted(id);
        if (wasOpen && sameReader() && conversationApi.getState().currentConversationId === null) {
          void selectConversation(id);
        }
      };

      const send = async () => {
        if (!sameReader()) {
          unhideDeleted(id);
          return;
        }
        try {
          await apiClient.delete(`/conversations/${id}`, { organizationId });
          await invalidateLists();
        } catch (err) {
          const fallback = t("failedDeleteConversation");
          const message =
            err instanceof ApiError && err.status === 404
              ? fallback
              : getErrorMessage(err, tErrors, fallback);
          setError(message);
          toast.error(message);
          bringBack();
        }
      };

      const timer = setTimeout(() => void send(), UNDO_MS);
      toast.success(t("conversationDeleted"), {
        duration: UNDO_MS,
        action: {
          label: t("undo"),
          onClick: () => {
            clearTimeout(timer);
            bringBack();
          },
        },
      });
    },
    [
      invalidateLists,
      selectConversation,
      setCurrentConversationId,
      setCurrentMessages,
      clearMessages,
      hideDeleted,
      unhideDeleted,
      scoped,
      setError,
      t,
      tErrors,
      conversationApi,
    ],
  );

  const renameConversation = useCallback(
    async (id: string, title: string) => {
      try {
        await apiClient.patch(`/conversations/${id}`, { title });
        await invalidateConversation(id);
        toast.success(t("conversationRenamed"));
      } catch (err) {
        const message = getErrorMessage(err, tErrors, t("failedRenameConversation"));
        setError(message);
        toast.error(message);
      }
    },
    [invalidateConversation, setError, t, tErrors],
  );
  const startNewChat = useCallback(
    async (projectId: string | null = null) => {
      // A new chat starts with the user's default agent when one is starred,
      // and otherwise with AgenticOS: the picker resolves an empty choice to
      // it. Mid-thread switches stay per-thread; this is the reset point. A
      // scoped chat keeps the agent its window is fixed on, and a default that
      // has since been unpublished resolves as an empty choice does.
      const { defaultAgentId, select } = selectionApi.getState();
      if (defaultAgentId) select(defaultAgentId);
      else if (!scoped) select(null);
      conversationApi.getState().setPendingProjectId(projectId);
      if (!scoped) useWorkOnStore.getState().resetDraft();
      // Even an empty stored conversation already has a project identity. A new
      // draft must not reuse it when entered from another project's New chat.
      clearMessages();
      setCurrentMessages([]);
      setCurrentConversationId(null);
      conversationApi.getState().requestComposerFocus();
      // Strip the stale ?id= immediately so a refresh mid-flight lands on a
      // fresh /chat instead of the old conversation. The new id will be set
      // by the WS conversation_created event on first message.
      if (!scoped) setUrlParam("id", null);
    },
    [
      clearMessages,
      setCurrentMessages,
      setCurrentConversationId,
      conversationApi,
      scoped,
      selectionApi,
    ],
  );

  return {
    conversations,
    /** How many threads match, not how many were fetched. */
    total,
    currentConversationId,
    currentMessages,
    isLoading,
    isListLoading: listLoading,
    error,
    fetchConversations,
    /**
     * Re-ask the server for every listing, and nothing else.
     *
     * The narrow half of `fetchConversations`, for a caller that knows the
     * stored rows have changed but is not opening one of them. Which agents
     * answered in a conversation is derived from its stored turns, so a row
     * fetched before the first answer was written carries no agent at all -
     * and nothing else in the client will ask again.
     */
    refreshConversations: invalidateLists,
    fetchMoreConversations,
    hasMore,
    createConversation,
    selectConversation,
    rereadConversation,
    hasEarlierMessages,
    isLoadingEarlier,
    loadEarlierMessages,
    archiveConversation,
    unarchiveConversation,
    forkConversation,
    setFavourite,
    markRead,
    deleteConversation,
    renameConversation,
    startNewChat,
  };
}

/** How often a listing with a thread at work in it is read again. */
const RUNNING_POLL_MS = 4000;
/** The same poll while the live-update socket carries the run's end as an event. */
const RUNNING_POLL_LIVE_MS = 30_000;

export interface ConversationSearchResult {
  id: string;
  title: string | null;
  updated_at: string;
  created_at?: string;
  snippet?: string;
  hits?: number;
  requires_rooms?: boolean;
  /** Who answered in it, when a list row for the thread says so. */
  agents?: Conversation["agents"];
  coding_agents?: Conversation["coding_agents"];
}

interface MessageSearchResult {
  conversation_id: string;
  title: string | null;
  updated_at: string;
  snippet: string;
  hits: number;
  requires_rooms?: boolean;
}

/** Search both titles and indexed messages; a failed half is an explicit query error. */
export function useConversationSearch(term: string) {
  const normalized = term.trim();
  const roomsEnabled = useRoomsEnabled();
  const params = listParams({ ...DEFAULT_QUERY, search: normalized });
  const queryClient = useQueryClient();
  return useQuery({
    queryKey: qk.conversations.search(normalized),
    queryFn: async (): Promise<{ items: ConversationSearchResult[] }> => {
      const [titles, messages] = await Promise.all([
        apiClient.get<ConversationListResponse>(`/conversations?${params}`),
        apiClient.get<{ items: MessageSearchResult[] }>(
          `/conversations/search?${new URLSearchParams({ query: normalized, limit: "40" })}`,
        ),
      ]);
      // A message hit names no agents; a list row for the same thread does -
      // the title match, or the sidebar's own rows already in the cache.
      const rows = new Map<string, Conversation>();
      for (const [, list] of queryClient.getQueriesData<ConversationListResponse>({
        queryKey: qk.conversations.list(),
      })) {
        for (const row of list?.items ?? []) rows.set(row.id, row);
      }
      for (const title of titles.items) rows.set(title.id, title);
      const faces = (id: string) => ({
        agents: rows.get(id)?.agents,
        coding_agents: rows.get(id)?.coding_agents,
      });
      const results = new Map<string, ConversationSearchResult>();
      for (const hit of messages.items) {
        results.set(hit.conversation_id, {
          ...hit,
          id: hit.conversation_id,
          ...faces(hit.conversation_id),
        });
      }
      for (const title of titles.items) {
        if (!results.has(title.id)) {
          results.set(title.id, {
            id: title.id,
            title: title.title ?? null,
            requires_rooms: title.requires_rooms ?? title.kind === "room",
            updated_at: title.updated_at || title.created_at,
            ...faces(title.id),
          });
        }
      }
      return { items: [...results.values()] };
    },
    // The query retains its previous data when a refetch fails or pauses.
    select: (data) =>
      roomsEnabled ? data : { items: data.items.filter((item) => item.requires_rooms === false) },
    enabled: normalized !== "",
  });
}
