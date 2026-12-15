"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { getErrorMessage } from "@/lib/api-error";
import {
  archiveMcpConnection,
  deleteArchivedMcpConnection,
  listAgentArchivedConnections,
  listArchivedMcpConnections,
  mcpConnectionArchiveImpact,
  restoreMcpConnection,
  type McpArchiveScope,
} from "@/lib/mcp-connection-archive-api";
import { qk } from "@/lib/query-keys";

/** One owner's archived connections; off for a scope the caller may not manage. */
export function useArchivedMcpConnections(scope: McpArchiveScope, enabled = true) {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.mcpConnections.archived(scope),
    queryFn: () => listArchivedMcpConnections(scope),
    enabled,
  });
  return { connections: data ?? [], isLoading: enabled && isLoading, error, refetch };
}

/**
 * The archived organization connections one agent binds, for a reader who may not
 * list the organization's archived connections.
 */
export function useAgentArchivedConnections(agentId: string, enabled: boolean) {
  const { data } = useQuery({
    queryKey: qk.agents.archivedConnections(agentId),
    queryFn: () => listAgentArchivedConnections(agentId),
    enabled,
  });
  return data ?? [];
}

/**
 * What archiving one connection reaches, read while its confirmation is open.
 * Never cached: an agent bound a minute ago belongs in the list.
 */
export function useMcpConnectionArchiveImpact(
  scope: McpArchiveScope,
  connectionId: string,
  enabled: boolean,
) {
  const { data, isFetching, error } = useQuery({
    queryKey: qk.mcpConnections.archiveImpact(scope, connectionId),
    queryFn: () => mcpConnectionArchiveImpact(scope, connectionId),
    enabled,
    staleTime: 0,
  });
  return {
    impact: data ?? null,
    /** A current answer is in hand: not a cached one being re-read, not a failure. */
    current: data !== undefined && !isFetching && error === null,
    failed: error !== null,
  };
}

/**
 * Archive, restore and delete a connection; every listing that shows one is
 * refreshed. A restore whose check failed says the connection needs connecting
 * again rather than that it is back.
 */
export function useMcpConnectionArchive(scope: McpArchiveScope) {
  const queryClient = useQueryClient();
  const t = useTranslations("mcp.archive");
  const tErrors = useTranslations("errors");
  const settle = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: qk.mcpConnections.all() }),
      queryClient.invalidateQueries({ queryKey: qk.mcpServers.lists() }),
      queryClient.invalidateQueries({ queryKey: qk.mcpServers.entries() }),
      queryClient.invalidateQueries({ queryKey: qk.housekeeping.everywhere() }),
    ]);
  const onError = (error: unknown) => toast.error(getErrorMessage(error, tErrors));
  const archive = useMutation({
    mutationFn: (id: string) => archiveMcpConnection(scope, id),
    onSuccess: async () => {
      await settle();
      toast.success(t("archived"));
    },
    onError,
  });
  const restore = useMutation({
    mutationFn: (id: string) => restoreMcpConnection(scope, id),
    onSuccess: async (restored) => {
      await settle();
      if (restored.needs_reconnect) toast.warning(t("restoredNeedsReconnect"));
      else toast.success(t("restored"));
    },
    onError,
  });
  const remove = useMutation({
    mutationFn: (id: string) => deleteArchivedMcpConnection(scope, id),
    onSuccess: async () => {
      await settle();
      toast.success(t("deleted"));
    },
    onError,
  });
  return { archive, restore, remove };
}
