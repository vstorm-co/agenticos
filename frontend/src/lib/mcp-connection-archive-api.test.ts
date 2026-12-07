import { beforeEach, expect, it, vi } from "vitest";

import { apiClient } from "./api-client";
import {
  archiveMcpConnection,
  deleteArchivedMcpConnection,
  listArchivedMcpConnections,
  mcpConnectionArchiveImpact,
  restoreMcpConnection,
} from "./mcp-connection-archive-api";

vi.mock("./api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
}));

beforeEach(() => vi.clearAllMocks());

it("lists only the archived connections of the organization or of the member", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({
    items: [
      { id: "a", archived_at: "2026-12-01T00:00:00Z" },
      { id: "b", archived_at: null },
    ],
  });

  const organization = await listArchivedMcpConnections("organization");
  await listArchivedMcpConnections("personal");

  expect(organization.map((c) => c.id)).toEqual(["a"]);
  expect(apiClient.get).toHaveBeenCalledWith("/mcp-connections?include_archived=true");
  expect(apiClient.get).toHaveBeenCalledWith("/me/mcp-connections?include_archived=true");
});

it("reads the impact, archives, restores and deletes under the scope's own path", async () => {
  await mcpConnectionArchiveImpact("organization", "c1");
  await archiveMcpConnection("personal", "c1");
  await restoreMcpConnection("organization", "c1");
  await deleteArchivedMcpConnection("personal", "c1");

  expect(apiClient.get).toHaveBeenCalledWith("/mcp-connections/c1/archive-impact");
  expect(apiClient.post).toHaveBeenCalledWith("/me/mcp-connections/c1/archive");
  expect(apiClient.post).toHaveBeenCalledWith("/mcp-connections/c1/unarchive");
  expect(apiClient.delete).toHaveBeenCalledWith("/me/mcp-connections/c1");
});
