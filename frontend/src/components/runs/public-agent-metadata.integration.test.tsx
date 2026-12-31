import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OrdinaryAgentRoute } from "@/components/agents/ordinary-agent-route";
import { apiClient } from "@/lib/api-client";
import type { AgentCard } from "@/lib/agent-card-api";
import { DEFAULT_RUN_FILTERS, RunFilterBar } from "./run-filter-bar";
import { VersionStrip } from "./version-strip";

vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn() } }));
vi.mock("@/hooks", async () => {
  const { useAllAgentVersions } = await import("@/hooks/use-agents");
  return {
    useAllAgentVersions,
    usePermissions: () => ({ can: () => true }),
    useAgents: () => ({ agents: [] }),
    useMembers: () => ({ members: [] }),
    useGroups: () => ({ groups: [], isLoading: false }),
    useUsageStats: () => ({ usage: null }),
    useVersionUsage: () => ({
      byVersion: [
        {
          agent_version_id: "version-1",
          version: 1,
          runs: 4,
          completed_runs: 4,
          p95_ms: 900,
          avg_cost_usd: "0.01",
          like_count: 0,
          rating_count: 0,
        },
      ],
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    }),
  };
});
vi.mock("@/stores", () => ({
  useOrgStore: (select: (state: { activeOrgId: null }) => unknown) => select({ activeOrgId: null }),
}));

const card: AgentCard = {
  id: "agent-1",
  slug: "support",
  name: "Support",
  description: null,
  kind: "agent",
  status: "published",
  current_version_id: "version-1",
  current_version: 1,
  can_run: true,
  can_edit: false,
  can_publish: false,
  can_view_configuration: false,
  has_avatar: false,
  avatar_color: null,
  categories: [],
  tags: [],
  starters: [],
};
const period = { preset: "30d", from: "2026-07-16", to: "2026-08-14" } as const;
function mount() {
  return render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <OrdinaryAgentRoute agentId={card.id}>
        <p>Recorded result</p>
      </OrdinaryAgentRoute>
      <VersionStrip agentId={card.id} period={period} />
      <RunFilterBar
        agentId={card.id}
        period={period}
        filters={DEFAULT_RUN_FILTERS}
        onChange={vi.fn()}
        onAgentChange={vi.fn()}
      />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(apiClient.get).mockImplementation(async (url) => {
    if (url === `/agents/${card.id}/card`) return card;
    throw new Error(`Unexpected configuration request: ${url}`);
  });
});

describe("operational results without agent configuration access", () => {
  it("keeps results and per-version usage visible using only public metadata", async () => {
    mount();
    expect(await screen.findByText("Current")).toBeVisible();
    expect(screen.getByText("Recorded result")).toBeVisible();
    expect(screen.getByText("4 runs")).toBeVisible();
    expect(screen.queryByRole("combobox", { name: "Filter by version" })).not.toBeInTheDocument();
    expect(apiClient.get).toHaveBeenCalledExactlyOnceWith(`/agents/${card.id}/card`);
  });

  it("requests version options only after configuration access is confirmed", async () => {
    vi.mocked(apiClient.get).mockImplementation(async (url) => {
      if (url === `/agents/${card.id}/card`) return { ...card, can_view_configuration: true };
      if (url === `/agents/${card.id}/versions`)
        return { items: [{ id: "version-1", version: 1 }], total: 1 };
      throw new Error(`Unexpected request: ${url}`);
    });
    mount();
    expect(await screen.findByRole("combobox", { name: "Filter by version" })).toBeVisible();
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith(`/agents/${card.id}/versions`, {
        params: { skip: "0", limit: "100" },
      }),
    );
    expect(apiClient.get).not.toHaveBeenCalledWith(`/agents/${card.id}`);
  });

  it("never requests configuration while public metadata is still pending", () => {
    vi.mocked(apiClient.get).mockReturnValue(new Promise(() => {}));
    mount();
    expect(screen.getByText("Recorded result")).toBeVisible();
    expect(screen.getByText("4 runs")).toBeVisible();
    expect(screen.queryByRole("combobox", { name: "Filter by version" })).not.toBeInTheDocument();
    expect(apiClient.get).toHaveBeenCalledExactlyOnceWith(`/agents/${card.id}/card`);
  });

  it("recognizes a system agent through its public kind without fetching a spec", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ ...card, kind: "judge", name: "Quality judge" });
    mount();
    expect(
      await screen.findByRole("heading", { name: "Quality judge is a system agent" }),
    ).toBeVisible();
    expect(screen.queryByText("Recorded result")).not.toBeInTheDocument();
    expect(apiClient.get).toHaveBeenCalledExactlyOnceWith(`/agents/${card.id}/card`);
  });
});
