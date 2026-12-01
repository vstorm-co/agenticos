import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ActiveOrgGuard } from "@/components/layout/active-org-guard";
import { ApiError, apiClient } from "@/lib/api-client";
import type { AgentCard } from "@/lib/agent-card-api";
import { qk } from "@/lib/query-keys";
import { useAuthStore, useOrgStore } from "@/stores";
import { useAgentCard } from "./use-agent-card";

vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  apiClient: { get: vi.fn() },
}));

const PERSONAL = "personal";
const SHARED = "shared";
const card: AgentCard = {
  id: "agent-1",
  slug: "support",
  name: "Shared support",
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
function useDiscoveryState() {
  const { data, error, isPending, isError } = useAgentCard(card.id);
  return { data, error, isPending, isError };
}
let client: QueryClient;
let readCard: (tenant: string | null) => Promise<AgentCard>;
function wrapper({ children }: { children: ReactNode }) {
  return (
    <QueryClientProvider client={client}>
      <ActiveOrgGuard />
      {children}
    </QueryClientProvider>
  );
}
beforeEach(() => {
  client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: 5 * 60 * 1000 } },
  });
  useOrgStore.setState({ activeOrgId: PERSONAL, refusedOrgIds: [] });
  useAuthStore.getState().setSessionOwnerId("owner");
  readCard = async (tenant) => {
    if (tenant !== SHARED) throw new ApiError(404, "Agent not found");
    return card;
  };
  vi.mocked(apiClient.get).mockReset();
  vi.mocked(apiClient.get).mockImplementation(async (path) => {
    if (path === "/orgs")
      return {
        items: [
          { id: PERSONAL, name: "Personal", is_personal: true, is_default: true },
          { id: SHARED, name: "Shared", is_personal: false, is_default: false },
        ],
      };
    if (path === "/me/permissions")
      return { permissions: [], organization_id: useOrgStore.getState().activeOrgId };
    if (path === `/agents/${card.id}/card`) return readCard(useOrgStore.getState().activeOrgId);
    throw new Error(`Unexpected request: ${path}`);
  });
});
afterEach(() => {
  cleanup();
  client.clear();
  useOrgStore.setState({ activeOrgId: null });
  useAuthStore.getState().setSessionOwnerId(null);
});

describe("public agent discovery across the real organization cache reset", () => {
  it("recovers a same-page wrong-organization 404 when the member selects the shared organization", async () => {
    const { result } = renderHook(useDiscoveryState, { wrapper });
    await waitFor(() => expect(result.current.isError).toBe(true));
    await act(async () => useOrgStore.getState().setActiveOrgId(SHARED));
    await waitFor(() => expect(result.current.data?.name).toBe("Shared support"));
    expect(result.current.error).toBeNull();
    expect(client.getQueryData(qk.agents.card(card.id, PERSONAL, "owner"))).toBeUndefined();
    expect(result.current.data?.can_view_configuration).toBe(false);
    expect(
      vi.mocked(apiClient.get).mock.calls.filter(([path]) => path.endsWith("/card")),
    ).toHaveLength(2);
  });

  it("does not carry old-organization configuration authority into a pending public read", async () => {
    readCard = async (tenant) =>
      tenant === PERSONAL ? { ...card, can_view_configuration: true } : new Promise(() => {});
    const { result } = renderHook(useDiscoveryState, { wrapper });
    await waitFor(() => expect(result.current.data?.can_view_configuration).toBe(true));
    await act(async () => useOrgStore.getState().setActiveOrgId(SHARED));
    expect(result.current.data).toBeUndefined();
    expect(result.current.isPending).toBe(true);
  });

  it("ignores an old-organization card arriving after the new public profile", async () => {
    let finishOld: ((value: AgentCard) => void) | undefined;
    readCard = async (tenant) =>
      tenant === PERSONAL
        ? new Promise((resolve) => {
            finishOld = resolve;
          })
        : card;
    const { result } = renderHook(useDiscoveryState, { wrapper });
    await waitFor(() => expect(finishOld).toBeDefined());
    await act(async () => useOrgStore.getState().setActiveOrgId(SHARED));
    await waitFor(() => expect(result.current.data?.name).toBe("Shared support"));
    await act(async () =>
      finishOld?.({ ...card, name: "Old private agent", can_view_configuration: true }),
    );
    expect(result.current.data?.name).toBe("Shared support");
    expect(result.current.data?.can_view_configuration).toBe(false);
  });

  it("does not inherit an owner's configuration authority when the account changes in the same organization", async () => {
    let finishMember: ((value: AgentCard) => void) | undefined;
    readCard = async () =>
      useAuthStore.getState().sessionOwnerId === "owner"
        ? { ...card, can_view_configuration: true }
        : new Promise((resolve) => {
            finishMember = resolve;
          });
    const { result } = renderHook(useDiscoveryState, { wrapper });
    await waitFor(() => expect(result.current.data?.can_view_configuration).toBe(true));
    await act(async () => useAuthStore.getState().setSessionOwnerId("member"));
    expect(result.current.data).toBeUndefined();
    await waitFor(() => expect(finishMember).toBeDefined());
    await act(async () => finishMember?.(card));
    await waitFor(() => expect(result.current.data?.can_view_configuration).toBe(false));
  });

  it("keeps publication and permission invalidation under the shared agents prefix", async () => {
    readCard = async () => ({ ...card, can_view_configuration: true });
    const { result } = renderHook(useDiscoveryState, { wrapper });
    await waitFor(() => expect(result.current.data?.can_view_configuration).toBe(true));
    readCard = async () => card;
    await act(async () => {
      await client.invalidateQueries({ queryKey: qk.agents.all() });
    });
    await waitFor(() => expect(result.current.data?.can_view_configuration).toBe(false));
  });
});
