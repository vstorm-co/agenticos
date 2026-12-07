"use client";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";

import { qk } from "@/lib/query-keys";
import { listMcpConnections } from "@/lib/mcp-connections-api";
import { listOrgMcpConnections } from "@/lib/org-mcp-connections-api";
import type { McpServerRef } from "@/lib/tool-steps";

import { useMentionables } from "./use-mentionables";
import { usePermissions } from "./use-permissions";

/**
 * The MCP servers this caller could be talking to, for naming their tool calls.
 *
 * A tool call reaches the transcript as a name and some arguments - nothing on it says
 * it came from an MCP server. What identifies one is the prefix the backend puts on
 * every tool it exposes, which is the connection's name, so matching a call against
 * the servers this caller can see is the only way to turn `linear_create_issue` into
 * *Linear · Create issue*.
 *
 * The answering agent's own servers come first, from its chat mentions: every member
 * who can chat with it may read them, and they carry the catalog's name ("GitHub",
 * not "github") and the prefix as the backend computed it. The connection lists add
 * the servers of agents no longer bound to them - the organization's only for a
 * caller who manages connections, because anybody else is refused that list.
 *
 * A miss is not a failure. An agent whose server has since been deleted gets the
 * humanised tool name - which is what the step showed before any of this.
 */
export function useMcpToolServers(agentId: string | null = null): McpServerRef[] {
  const { can } = usePermissions();
  const { items: mentionables } = useMentionables(agentId);
  const { data: personal = [] } = useQuery({
    queryKey: qk.mcpConnections.list(),
    queryFn: listMcpConnections,
    staleTime: 5 * 60 * 1000,
  });
  const { data: organization = [] } = useQuery({
    queryKey: qk.mcpConnections.org(),
    queryFn: listOrgMcpConnections,
    staleTime: 5 * 60 * 1000,
    enabled: can("mcp:manage"),
  });

  return useMemo(
    () => [
      ...mentionables.flatMap((item) => {
        const prefix = item.kind === "mcp" ? item.detail?.match(/^(.+)_\*$/)?.[1] : undefined;
        return prefix === undefined
          ? []
          : [{ name: item.name, url: item.host ? `https://${item.host}` : "", prefix }];
      }),
      ...organization.map(({ name, url }) => ({ name, url })),
      ...personal.map(({ name, url }) => ({ name, url })),
    ],
    [mentionables, organization, personal],
  );
}
