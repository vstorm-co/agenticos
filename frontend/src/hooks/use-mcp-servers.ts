"use client";

import { useEffect, useMemo, useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import { apiClient } from "@/lib/api-client";
import type { McpToolInfo } from "@/lib/mcp-connections-api";
import { mergeServers, type McpServerRow } from "@/lib/mcp-servers";
import { qk } from "@/lib/query-keys";
import { DASHBOARD_FRESHNESS } from "@/lib/query-freshness";
import type { McpCatalog, McpServerStateFilter, PlatformMcpToolList } from "@/types/mcp";
import { Perm } from "@/types/permissions";
import { usePermissions } from "./use-permissions";
import { useMcpConnections } from "./use-mcp-connections";
import { useOrgMcpConnections } from "./use-org-mcp-connections";

/**
 * The organization's MCP catalog.
 *
 * Cached indefinitely: the list is hand-curated in the backend and changes when
 * it is redeployed, not while someone is reading it.
 */
export function useMcpCatalog(enabled = true) {
  const { data, isLoading, error } = useQuery({
    queryKey: qk.mcpServers.catalog(),
    queryFn: () => apiClient.get<McpCatalog>("/agents/mcp-catalog"),
    staleTime: Infinity,
    enabled,
  });
  return { servers: data?.items ?? [], isLoading, error };
}

/**
 * One server by its key: curated, mirrored or a saved custom server. Entries
 * outside the curated catalog use bounded lookups. Null while looking and
 * when a bookmarked key no longer names an accessible server.
 */
export function useMcpServerEntry(key: string | null, enabled = true) {
  const { servers, isLoading: catalogLoading } = useMcpCatalog(enabled);
  const curated = key === null ? null : (servers.find((server) => server.key === key) ?? null);
  const mirrored = useQuery({
    queryKey: qk.mcpServers.entry(key ?? ""),
    queryFn: async () => {
      const path = `/agents/mcp-servers?q=${encodeURIComponent(key ?? "")}&limit=10`;
      const listed = await apiClient.get<McpCatalog>(path);
      if (listed.items.some((server) => server.key === key)) return listed;
      // Saved accounts stay manageable even when a failed audit hides their
      // registry entry from browsing. Do not turn a bookmark into a dead end.
      return apiClient.get<McpCatalog>(`${path}&state=connected`);
    },
    enabled: enabled && key !== null && !catalogLoading && curated === null,
    ...DASHBOARD_FRESHNESS,
  });
  const entry = curated ?? mirrored.data?.items.find((server) => server.key === key) ?? null;
  return { entry, isLoading: entry === null && (catalogLoading || mirrored.isLoading) };
}

/**
 * The tools of this deployment's own MCP server, for a platform binding to pick from.
 *
 * Cached indefinitely for the same reason as the catalog: they change on redeploy.
 */
export function usePlatformMcpTools({ enabled = true }: { enabled?: boolean } = {}) {
  const { data, isLoading, error } = useQuery({
    queryKey: qk.mcpServers.platformTools(),
    queryFn: () => apiClient.get<PlatformMcpToolList>("/agents/platform-mcp-tools"),
    staleTime: Infinity,
    enabled,
  });
  return { tools: data?.items ?? [], isLoading, error };
}

/** What one page of the server list holds. */
/** Fill complete rows at each of the catalog's one- through four-column breakpoints. */
export const MCP_PAGE_SIZE = 48;

/**
 * One page of the MCP list, filtered before paging with accessible saved accounts.
 *
 * A request rather than a filter, which is the opposite of what this page used
 * to do. The curated hundred could be held and filtered in the browser; the
 * 5,703 registry rows behind them cannot, and merging two paged sources in the
 * browser means the browser working out which page of which source a page of the
 * list needs. The server joins them and answers with rows.
 *
 * `registryTotal` is what the mirror holds, which the count line needs to say
 * what the list reaches - zero until `agenticos cmd mcp-registry-sync` has run.
 */
export function useMcpCatalogPage(
  query: string,
  category: string,
  auth: string,
  page: number,
  enabled = true,
  state: McpServerStateFilter = "all",
  { skip, limit }: { skip: number; limit: number } = {
    skip: page * MCP_PAGE_SIZE,
    limit: MCP_PAGE_SIZE,
  },
) {
  const needle = query.trim();
  const { data, isLoading, isFetching, isPlaceholderData, error, refetch } = useQuery({
    queryKey: qk.mcpServers.listPage(needle, category, auth, skip, limit, state),
    enabled,
    queryFn: () =>
      apiClient.get<McpCatalog>(
        `/agents/mcp-servers?q=${encodeURIComponent(needle)}` +
          `&category=${encodeURIComponent(category)}` +
          `&auth=${encodeURIComponent(auth)}` +
          `&state=${state}` +
          `&skip=${skip}&limit=${limit}`,
      ),
    ...DASHBOARD_FRESHNESS,
  });
  return {
    servers: data?.items ?? [],
    total: data?.total ?? 0,
    registryTotal: data?.registry_total ?? 0,
    isLoading,
    isFetching,
    isPlaceholderData,
    error,
    refetch,
  };
}

/** How many servers one request of `useMcpCatalogEvery` reads. */
const EVERY_PAGE_SIZE = 100;

/**
 * Every server of one filtered listing, its pages read one after another, in the
 * shape `useMcpCatalogPage` answers - for a view that must not lose what is past
 * the first page.
 */
export function useMcpCatalogEvery(
  query: string,
  category: string,
  auth: string,
  enabled: boolean,
  state: McpServerStateFilter,
) {
  const needle = query.trim();
  const {
    data,
    isLoading,
    isFetching,
    error,
    refetch,
    hasNextPage,
    isFetchingNextPage,
    fetchNextPage,
  } = useInfiniteQuery({
    queryKey: qk.mcpServers.listEvery(needle, category, auth, state),
    enabled,
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      apiClient.get<McpCatalog>(
        `/agents/mcp-servers?q=${encodeURIComponent(needle)}` +
          `&category=${encodeURIComponent(category)}` +
          `&auth=${encodeURIComponent(auth)}` +
          `&state=${state}` +
          `&skip=${pageParam}&limit=${EVERY_PAGE_SIZE}`,
      ),
    getNextPageParam: (last, pages) => {
      const read = pages.reduce((count, page) => count + page.items.length, 0);
      return last.items.length > 0 && read < last.total ? read : undefined;
    },
    ...DASHBOARD_FRESHNESS,
  });
  useEffect(() => {
    if (hasNextPage && !isFetchingNextPage && error === null) void fetchNextPage();
  }, [hasNextPage, isFetchingNextPage, error, fetchNextPage]);
  return {
    servers: data?.pages.flatMap((page) => page.items) ?? [],
    total: data?.pages[0]?.total ?? 0,
    registryTotal: data?.pages[0]?.registry_total ?? 0,
    isLoading: isLoading || (hasNextPage && error === null),
    isFetching,
    isPlaceholderData: false,
    error,
    refetch,
  };
}

export type { McpServerRow };

/**
 * Every MCP server, with who has connected it and what it offers.
 *
 * One hook for what used to be two pages. The catalog says which servers exist;
 * the two connection lists say who holds a credential to each. Presenting those
 * as separate screens is what made the difference between them unanswerable, so
 * they are joined here and the page renders rows.
 *
 * Probe results are held in local state rather than the query cache because
 * they are not a resource anyone can GET - they exist only as the answer to a
 * check somebody asked for. The lists, which a check does change server-side,
 * are refetched by the hook that owns them.
 */
export function useMcpServers({
  retryOnMount = true,
  enabled = true,
}: { retryOnMount?: boolean; enabled?: boolean } = {}) {
  const { can, isLoading: permissionsLoading } = usePermissions();
  const catalog = useQuery({
    queryKey: qk.mcpServers.catalog(),
    queryFn: () => apiClient.get<McpCatalog>("/agents/mcp-catalog"),
    staleTime: Infinity,
    enabled,
  });
  const organization = useOrgMcpConnections({
    enabled: enabled && can(Perm.mcpManage),
    retryOnMount,
  });
  const personal = useMcpConnections({ enabled });

  const [toolsByConnection, setToolsByConnection] = useState<Record<string, McpToolInfo[]>>({});

  const rows = useMemo(
    () => mergeServers(catalog.data?.items ?? [], organization.connections, personal.connections),
    [catalog.data, organization.connections, personal.connections],
  );

  return {
    rows,
    isLoading:
      permissionsLoading || catalog.isLoading || organization.isLoading || personal.isLoading,
    /**
     * A failure everybody's view depends on is reported — the catalog and the
     * caller's own connections. The organization list's is not: its failure
     * must not prevent managing a personal account. Members without
     * `mcp:manage` do not request that list at all. A failed catalog is the
     * opposite case — without it `mergeServers` yields an empty page dressed
     * as "no servers", on the one deployment state that cannot be true.
     */
    error: catalog.error ?? personal.error,
    retry: async () => {
      await Promise.all([catalog.refetch(), personal.refresh()]);
    },
    organization,
    personal,
    /** Tools discovered by a check in this session, keyed by connection id. */
    toolsByConnection,
    recordTools: (connectionId: string, tools: McpToolInfo[]) =>
      setToolsByConnection((previous) => ({ ...previous, [connectionId]: tools })),
  };
}
