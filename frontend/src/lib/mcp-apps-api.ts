/**
 * The MCP Apps page a tool call is shown with, and the calls it makes back (#3450).
 *
 * A page runs in an opaque-origin sandbox with a connection-specific origin
 * allowlist; calls it asks of its server come through here: the backend checks each request against the
 * call it belongs to - who may read the conversation, the run's tools and
 * approvals, the connection as it is now - and relays it with the connection's
 * credential, which never reaches the browser.
 */

import { apiClient } from "./api-client";

/** What the console has of a call's page: where it is, and what the call was. */
export interface McpAppData {
  /** The name registered by the MCP server, without an agent binding prefix. */
  tool_name: string;
  /** The actual server-declared input schema for this tool. */
  tool_input_schema: Record<string, unknown>;
  /** The page's `ui://` address on its server. */
  resource_uri: string;
  /** The arguments the model called the tool with. */
  tool_input: Record<string, unknown>;
  /** The server's `CallToolResult`, in MCP wire form. */
  result: Record<string, unknown>;
}

function root(conversationId: string, toolCallId: string): string {
  return `/conversations/${conversationId}/tool-calls/${encodeURIComponent(toolCallId)}/app`;
}

/** A signed page address and the nonce authenticating its document-bound bridge. */
export interface McpAppAddress {
  url: string;
  bridge_nonce: string;
}

export function mcpAppFrameUrl(
  conversationId: string,
  messageId: string,
  toolCallId: string,
): Promise<McpAppAddress> {
  return apiClient.post<McpAppAddress>(
    `${root(conversationId, toolCallId)}?message_id=${encodeURIComponent(messageId)}`,
  );
}

/** A page's `tools/call`, relayed: the server's `CallToolResult`, `isError` included. */
export function mcpAppCallTool(
  conversationId: string,
  messageId: string,
  toolCallId: string,
  name: string,
  args: Record<string, unknown>,
  approvalId?: string,
): Promise<Record<string, unknown>> {
  return apiClient.post(
    `${root(conversationId, toolCallId)}/tools-call?message_id=${encodeURIComponent(messageId)}`,
    {
      name,
      arguments: args,
      ...(approvalId ? { approval_id: approvalId } : {}),
    },
  );
}

/** A page's `resources/read` of a `ui://` resource on its server. */
export function mcpAppReadResource(
  conversationId: string,
  messageId: string,
  toolCallId: string,
  uri: string,
  signal?: AbortSignal,
): Promise<Record<string, unknown>> {
  return apiClient.post(
    `${root(conversationId, toolCallId)}/resources-read?message_id=${encodeURIComponent(messageId)}`,
    { uri },
    signal ? { signal } : undefined,
  );
}

/** A page's pending request, visible to its requester without approval-queue access. */
export interface McpAppApprovalStatus {
  status: "pending" | "approved" | "rejected" | "expired";
  can_decide: boolean;
}

export function mcpAppApprovalStatus(
  conversationId: string,
  messageId: string,
  toolCallId: string,
  approvalId: string,
  signal: AbortSignal,
): Promise<McpAppApprovalStatus> {
  return apiClient.get(
    `${root(conversationId, toolCallId)}/approvals/${encodeURIComponent(approvalId)}`,
    { params: { message_id: messageId }, signal },
  );
}
