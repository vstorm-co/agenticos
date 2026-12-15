/**
 * Archiving MCP connections, the organization's and a member's own alike.
 *
 * An archived connection keeps its credential, tools and bindings; nothing uses
 * it until it is restored. The default listings leave it out, so these calls
 * are the only way the console reads one.
 */

import type { AgentUsage } from "@/types/agents";
import { apiClient } from "./api-client";
import type { McpConnectionRecord } from "./mcp-connections-api";

export type McpArchiveScope = "organization" | "personal";

export interface McpConnectionArchiveImpact {
  /** Live agents binding it that the caller may see. */
  agents: AgentUsage[];
  /** Other live agents binding it, counted, not named. */
  hidden_agents: number;
  /** Active routines whose webhook was registered through it. */
  routines: number;
  /** Active watches reading it; they pause. */
  watches: number;
  /** Published workflows with an MCP call step on it; those steps fail. */
  workflows: number;
}

export interface RestoredMcpConnection extends McpConnectionRecord {
  /** The check after the restore failed, so the connection is connected again first. */
  needs_reconnect: boolean;
}

function root(scope: McpArchiveScope): string {
  return scope === "organization" ? "/mcp-connections" : "/me/mcp-connections";
}

export async function listArchivedMcpConnections(
  scope: McpArchiveScope,
): Promise<McpConnectionRecord[]> {
  const data = await apiClient.get<{ items: McpConnectionRecord[] }>(
    `${root(scope)}?include_archived=true`,
  );
  return data.items.filter((connection) => connection.archived_at);
}

export function mcpConnectionArchiveImpact(
  scope: McpArchiveScope,
  id: string,
): Promise<McpConnectionArchiveImpact> {
  return apiClient.get<McpConnectionArchiveImpact>(`${root(scope)}/${id}/archive-impact`);
}

export function archiveMcpConnection(
  scope: McpArchiveScope,
  id: string,
): Promise<McpConnectionRecord> {
  return apiClient.post<McpConnectionRecord>(`${root(scope)}/${id}/archive`);
}

export function restoreMcpConnection(
  scope: McpArchiveScope,
  id: string,
): Promise<RestoredMcpConnection> {
  return apiClient.post<RestoredMcpConnection>(`${root(scope)}/${id}/unarchive`);
}

export async function deleteArchivedMcpConnection(scope: McpArchiveScope, id: string) {
  await apiClient.delete(`${root(scope)}/${id}`);
}

/** An archived organization connection an agent's draft binds; readable without `mcp:manage`. */
export interface AgentArchivedConnection {
  id: string;
  name: string;
  archived_at: string;
}

export async function listAgentArchivedConnections(
  agentId: string,
): Promise<AgentArchivedConnection[]> {
  return apiClient.get<AgentArchivedConnection[]>(`/agents/${agentId}/archived-connections`);
}
