import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useOrgMcpConnections, useOrgMcpToolCalls } from "./use-org-mcp-connections";
import { apiClient } from "@/lib/api-client";
import type { OrgMcpConnectionRecord } from "@/lib/org-mcp-connections-api";
import { qk } from "@/lib/query-keys";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function record(overrides: Partial<OrgMcpConnectionRecord> = {}): OrgMcpConnectionRecord {
  return {
    id: "c1",
    name: "github",
    url: "https://api.githubcopilot.com/mcp/",
    has_auth_token: true,
    allowed_tools: null,
    is_enabled: true,
    include_instructions: false,
    mcp_apps: false,
    mcp_app_domains: [],
    auth_type: "bearer",
    oauth_authorized: false,
    authorized: true,
    last_status: "ok",
    last_error: null,
    last_checked_at: null,
    visibility: "org",
    catalog_key: "github",
    is_default: false,
    trust_read_only_hints: false,
    label: null,
    last_tools: null,
    granted_scopes: null,
    created_at: "2026-07-01T00:00:00Z",
    updated_at: null,
    ...overrides,
  };
}

async function loaded() {
  const hook = renderHook(() => useOrgMcpConnections(), { wrapper });
  await waitFor(() => expect(hook.result.current.isLoading).toBe(false));
  return hook;
}

describe("useOrgMcpConnections", () => {
  it("hides cached organization records when disabled and does not refetch them", async () => {
    const client = new QueryClient();
    client.setQueryData(qk.mcpConnections.org(), [record()]);
    const { result, rerender } = renderHook(({ enabled }) => useOrgMcpConnections({ enabled }), {
      initialProps: { enabled: true },
      wrapper: ({ children }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    });
    await waitFor(() => expect(result.current.isFetching).toBe(false));
    expect(result.current.connections).toHaveLength(1);
    rerender({ enabled: false });
    vi.mocked(apiClient.get).mockClear();
    expect(result.current.connections).toEqual([]);
    expect(result.current.isLoading).toBe(false);
    expect(result.current.error).toBeNull();
    await act(async () => {
      await result.current.refresh();
    });
    await act(async () => {
      await client.invalidateQueries({ queryKey: qk.mcpConnections.org() });
    });
    expect(apiClient.get).not.toHaveBeenCalled();
    client.clear();
  });
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue({ items: [record()], total: 1 });
  });

  it("reads the organization's servers, not the caller's own", async () => {
    // The two endpoints return the same shape, so calling the wrong one fails
    // no type check and no render - it just quietly puts one member's private
    // credentials in front of every agent author in the organization.
    const { result } = await loaded();

    expect(apiClient.get).toHaveBeenCalledWith("/mcp-connections");
    expect(result.current.connections.map((connection) => connection.id)).toEqual(["c1"]);
  });

  it("keeps the credential out of the record it caches", async () => {
    const { result } = await loaded();

    const connection = result.current.connections[0];
    expect(connection?.has_auth_token).toBe(true);
    expect(JSON.stringify(connection)).not.toContain('auth_token":"');
  });

  it("adds a created server to the list without a refetch", async () => {
    vi.mocked(apiClient.post).mockResolvedValue(record({ id: "c2", name: "linear" }));
    const { result } = await loaded();

    await act(async () => {
      await result.current.create({ name: "linear", url: "https://mcp.linear.app/sse" });
    });

    await waitFor(() =>
      expect(result.current.connections.map((connection) => connection.name)).toEqual([
        "github",
        "linear",
      ]),
    );
    expect(apiClient.get).toHaveBeenCalledTimes(1);
  });

  it("drops a removed server from the list", async () => {
    vi.mocked(apiClient.delete).mockResolvedValue(undefined);
    const { result } = await loaded();

    await act(async () => {
      await result.current.remove("c1");
    });

    await waitFor(() => expect(result.current.connections).toEqual([]));
  });

  it("refetches after a check, because the check writes the status it does not return", async () => {
    // The probe response carries tools and an error, never the row. Trusting it
    // would leave a red dot next to a server that just answered.
    vi.mocked(apiClient.post).mockResolvedValue({ ok: true, error: null, tools: [] });
    const { result } = await loaded();

    await act(async () => {
      await result.current.test("c1");
    });

    expect(apiClient.post).toHaveBeenCalledWith("/mcp-connections/c1/test");
    expect(apiClient.get).toHaveBeenCalledTimes(2);
  });

  it("reports a refusal rather than showing an empty organization", async () => {
    // An enabled query that fails must report the refusal. An empty list would read
    // as "your organization has connected nothing", which is a different and
    // wrong thing to tell somebody about to build an agent.
    vi.mocked(apiClient.get).mockRejectedValue(new Error("Insufficient permissions"));

    const { result } = await loaded();

    expect(result.current.error).toBe("Insufficient permissions");
    expect(result.current.connections).toEqual([]);
  });

  it("recovers a transient organization failure on a later mount", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const sharedWrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    vi.mocked(apiClient.get).mockRejectedValueOnce(new Error("Temporarily unavailable"));
    const first = renderHook(() => useOrgMcpConnections(), { wrapper: sharedWrapper });
    await waitFor(() => expect(first.result.current.error).toBe("Temporarily unavailable"));
    first.unmount();
    const second = renderHook(() => useOrgMcpConnections(), { wrapper: sharedWrapper });
    await waitFor(() => expect(second.result.current.connections).toHaveLength(1));
    expect(second.result.current.error).toBeNull();
    expect(apiClient.get).toHaveBeenCalledTimes(2);
    client.clear();
  });

  it("patches an edited server in place", async () => {
    // The list is the page; a refetch would blank the row somebody is editing.
    vi.mocked(apiClient.patch).mockResolvedValue(record({ is_enabled: false }));
    const { result } = await loaded();

    await act(async () => {
      await result.current.update("c1", { is_enabled: false });
    });

    expect(apiClient.patch).toHaveBeenCalledWith("/mcp-connections/c1", { is_enabled: false });
    await waitFor(() => expect(result.current.connections[0]?.is_enabled).toBe(false));
  });

  it("refreshes on demand", async () => {
    const { result } = await loaded();

    await act(async () => {
      await result.current.refresh();
    });

    expect(apiClient.get).toHaveBeenCalledTimes(2);
  });

  it("falls back to its own sentence when the refusal carries none", async () => {
    vi.mocked(apiClient.get).mockRejectedValue("boom");

    const { result } = renderHook(() => useOrgMcpConnections(), { wrapper });

    await waitFor(() =>
      expect(result.current.error).toBe("Failed to load the organization's MCP servers"),
    );
  });

  it("says nothing went wrong when nothing did", async () => {
    const { result } = await loaded();

    expect(result.current.error).toBeNull();
  });
});

describe("useOrgMcpToolCalls (#2072)", () => {
  it("reads what agents asked one server to do", async () => {
    const call = {
      tool: "search",
      status: "completed",
      started_at: "2026-10-10T10:00:00Z",
      duration_ms: 90,
      agent_id: "a1",
      agent_name: "Writer",
      run_id: "r1",
    };
    vi.mocked(apiClient.get).mockResolvedValue({ items: [call], total: 1 });

    const { result } = renderHook(() => useOrgMcpToolCalls("c1"), { wrapper });

    await waitFor(() => expect(result.current.calls).toEqual([call]));
    expect(apiClient.get).toHaveBeenCalledWith("/mcp-connections/c1/calls");
  });
});
