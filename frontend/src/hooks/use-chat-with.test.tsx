import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import { useAgentSelectionStore, useConversationStore, useChatStore, useOrgStore } from "@/stores";
import type { Organization } from "@/types/organization";
import type { Project } from "@/types/projects";
import { useChatWith } from "./use-chat-with";
import { useOrganizationList, useTenantId } from "./use-organizations";

const params = vi.hoisted(() => ({ value: new URLSearchParams() }));
vi.mock("next/navigation", () => ({ useSearchParams: () => params.value }));

type ProjectDetails = Pick<Project, "id" | "can_use" | "default_agent_id">;
const getProject = vi.hoisted(() => vi.fn<(id: string) => Promise<ProjectDetails>>());
vi.mock("@/lib/projects-api", () => ({ getProject }));

type OrganizationListResponse = {
  items: Pick<Organization, "id" | "is_default" | "is_personal">[];
  total: number;
};
const getApi = vi.hoisted(() => vi.fn<(path: string) => Promise<OrganizationListResponse>>());
vi.mock("@/lib/api-client", () => ({ apiClient: { get: getApi } }));

function Wrapper({ children }: { children: ReactNode }) {
  const [client] = useState(
    () => new QueryClient({ defaultOptions: { queries: { retry: false } } }),
  );
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  getApi.mockReset().mockResolvedValue({ items: [], total: 0 });
  getProject.mockReset().mockImplementation(async (id) => ({
    id,
    can_use: true,
    default_agent_id: "a-project",
  }));
  useAgentSelectionStore.setState({ selectedAgentId: "a-old", defaultAgentId: null });
  useChatStore.setState({
    messages: [{ id: "m-old", role: "user", content: "old question", timestamp: new Date() }],
  });
  useConversationStore.setState({ currentConversationId: "c-old", pendingProjectId: null });
  useOrgStore.getState().setActiveOrgId(null);
});

describe("useChatWith", () => {
  it("starts a new chat with the agent the address names, and takes the name off it", () => {
    window.history.replaceState({}, "", "/chat?with=a-1&view=archived");
    params.value = new URLSearchParams("with=a-1&view=archived");

    renderHook(() => useChatWith(), { wrapper: Wrapper });

    expect(useAgentSelectionStore.getState().selectedAgentId).toBe("a-1");
    expect(useConversationStore.getState().currentConversationId).toBeNull();
    expect(window.location.search).toBe("?view=archived");
  });

  it("leaves the chat alone without one", () => {
    params.value = new URLSearchParams("id=c-old");

    renderHook(() => useChatWith(), { wrapper: Wrapper });

    expect(useAgentSelectionStore.getState().selectedAgentId).toBe("a-old");
    expect(useConversationStore.getState().currentConversationId).toBe("c-old");
  });
  it("starts a blank chat through the normal action and consumes the desktop request", () => {
    window.history.replaceState({}, "", "/chat?new=first");
    params.value = new URLSearchParams("new=first");
    useAgentSelectionStore.setState({ defaultAgentId: "a-default" });
    useConversationStore.getState().setPendingProjectId("previous-project");

    renderHook(() => useChatWith(), { wrapper: Wrapper });

    expect(useConversationStore.getState().currentConversationId).toBeNull();
    expect(useConversationStore.getState().pendingProjectId).toBeNull();
    expect(useChatStore.getState().messages).toEqual([]);
    expect(useAgentSelectionStore.getState().selectedAgentId).toBe("a-default");
    expect(window.location.search).toBe("");
  });

  it("honors another click while chat is mounted, without consuming the same request twice", () => {
    window.history.replaceState({}, "", "/chat?new=first");
    params.value = new URLSearchParams("new=first");
    const { rerender } = renderHook(() => useChatWith(), { wrapper: Wrapper });
    act(() => {
      useConversationStore.getState().setCurrentConversationId("second-chat");
      useChatStore.setState({
        messages: [
          { id: "m-second", role: "user", content: "second question", timestamp: new Date() },
        ],
      });
    });
    rerender();
    expect(useChatStore.getState().messages).toHaveLength(1);

    window.history.replaceState({}, "", "/chat?new=second");
    params.value = new URLSearchParams("new=second");
    rerender();
    expect(useConversationStore.getState().currentConversationId).toBeNull();
    expect(useChatStore.getState().messages).toEqual([]);
  });

  it("starts a fresh project chat for each sidebar click while chat stays mounted", async () => {
    window.history.replaceState({}, "", "/chat?id=c-old");
    params.value = new URLSearchParams(window.location.search);
    const { rerender } = renderHook(() => useChatWith(), { wrapper: Wrapper });
    expect(useConversationStore.getState().currentConversationId).toBe("c-old");

    window.history.replaceState({}, "", "/chat?project=p-1&view=archived");
    params.value = new URLSearchParams(window.location.search);
    rerender();
    expect(useConversationStore.getState().currentConversationId).toBeNull();
    expect(useConversationStore.getState().pendingProjectId).toBe("p-1");
    expect(useChatStore.getState().messages).toEqual([]);
    expect(window.location.search).toBe("?view=archived");
    await waitFor(() =>
      expect(useAgentSelectionStore.getState().selectedAgentId).toBe("a-project"),
    );

    params.value = new URLSearchParams(window.location.search);
    rerender();
    act(() => {
      useConversationStore.getState().setCurrentConversationId("c-project");
      useAgentSelectionStore.getState().select("a-other");
    });

    window.history.replaceState({}, "", "/chat?project=p-1");
    params.value = new URLSearchParams(window.location.search);
    rerender();
    expect(useConversationStore.getState().currentConversationId).toBeNull();
    expect(useConversationStore.getState().pendingProjectId).toBe("p-1");
    expect(window.location.search).toBe("");
    await waitFor(() =>
      expect(useAgentSelectionStore.getState().selectedAgentId).toBe("a-project"),
    );
  });

  it("clears the pending project if its chat link cannot be read", async () => {
    getProject.mockRejectedValueOnce(new Error("Project not found"));
    window.history.replaceState({}, "", "/chat?project=p-gone");
    params.value = new URLSearchParams(window.location.search);

    renderHook(() => useChatWith(), { wrapper: Wrapper });

    expect(useConversationStore.getState().pendingProjectId).toBe("p-gone");
    await waitFor(() => expect(useConversationStore.getState().pendingProjectId).toBeNull());
    expect(window.location.search).toBe("");
  });

  it("keeps the agent selected for a different draft when project details arrive late", async () => {
    const project = Promise.withResolvers<ProjectDetails>();
    getProject.mockReturnValueOnce(project.promise);
    window.history.replaceState({}, "", "/chat?project=p-1");
    params.value = new URLSearchParams(window.location.search);

    renderHook(() => useChatWith(), { wrapper: Wrapper });
    await waitFor(() => expect(getProject).toHaveBeenCalledWith("p-1"));

    await act(async () => {
      useConversationStore.getState().setPendingProjectId("p-2");
      useAgentSelectionStore.getState().select("a-other");
      project.resolve({ id: "p-1", can_use: true, default_agent_id: "a-project" });
      await project.promise;
    });

    expect(useConversationStore.getState().pendingProjectId).toBe("p-2");
    expect(useAgentSelectionStore.getState().selectedAgentId).toBe("a-other");
  });

  it.each([
    { activeOrg: null, expectedTenant: "org-default", expectedAgent: "a-project" },
    // The project's agent belongs to the server default, so it is not applied;
    // the new chat starts on AgenticOS (an empty choice), not the previous agent.
    { activeOrg: "org-other", expectedTenant: "org-other", expectedAgent: null },
  ])(
    "keeps the project result scoped to the server default when the tenant resolves to $expectedTenant",
    async ({ activeOrg, expectedTenant, expectedAgent }) => {
      const organizations = Promise.withResolvers<OrganizationListResponse>();
      const membership = {
        items: [
          { id: "org-default", is_default: true, is_personal: false },
          { id: "org-other", is_default: false, is_personal: false },
        ],
        total: 2,
      };
      getApi.mockImplementation((path) =>
        path === "/orgs" ? organizations.promise : Promise.resolve({ items: [], total: 0 }),
      );
      const project = Promise.withResolvers<ProjectDetails>();
      getProject.mockReturnValueOnce(project.promise);
      window.history.replaceState({}, "", "/chat?project=p-1");
      params.value = new URLSearchParams(window.location.search);

      const { result } = renderHook(
        () => {
          useChatWith();
          return { tenant: useTenantId(), organizations: useOrganizationList().data };
        },
        { wrapper: Wrapper },
      );
      expect(result.current).toEqual({ tenant: null, organizations: undefined });
      expect(getProject).toHaveBeenCalledWith("p-1");
      expect(useConversationStore.getState().pendingProjectId).toBe("p-1");

      params.value = new URLSearchParams(window.location.search);
      await act(async () => {
        useOrgStore.getState().setActiveOrgId(activeOrg);
        organizations.resolve(membership);
        await organizations.promise;
      });
      await waitFor(() =>
        expect(result.current).toEqual({ tenant: expectedTenant, organizations: membership.items }),
      );

      await act(async () => {
        project.resolve({ id: "p-1", can_use: true, default_agent_id: "a-project" });
        await project.promise;
      });
      expect(useAgentSelectionStore.getState().selectedAgentId).toBe(expectedAgent);
    },
  );
});

it("accepts the same desktop request again after leaving the request route", () => {
  params.value = new URLSearchParams("new=again");
  const { rerender } = renderHook(() => useChatWith(), { wrapper: Wrapper });
  expect(useConversationStore.getState().currentConversationId).toBeNull();
  params.value = new URLSearchParams();
  rerender();
  act(() => useConversationStore.getState().setCurrentConversationId("opened-later"));
  params.value = new URLSearchParams("new=again");
  rerender();
  expect(useConversationStore.getState().currentConversationId).toBeNull();
});

it("does not consume an unchanged request again when another query field changes", () => {
  params.value = new URLSearchParams("new=once&with=a-1");
  const { rerender } = renderHook(() => useChatWith(), { wrapper: Wrapper });
  expect(useAgentSelectionStore.getState().selectedAgentId).toBe("a-1");
  act(() => useConversationStore.getState().setCurrentConversationId("keep-open"));
  params.value = new URLSearchParams("new=once&with=a-2");
  rerender();
  expect(useConversationStore.getState().currentConversationId).toBe("keep-open");
  expect(useAgentSelectionStore.getState().selectedAgentId).toBe("a-1");
});

it("returns to the same pinned agent after another selection in a mounted chat", () => {
  params.value = new URLSearchParams("with=help");
  const { rerender } = renderHook(() => useChatWith(), { wrapper: Wrapper });
  expect(useAgentSelectionStore.getState().selectedAgentId).toBe("help");
  params.value = new URLSearchParams();
  rerender();
  act(() => useAgentSelectionStore.getState().select("other"));
  params.value = new URLSearchParams("with=help");
  rerender();
  expect(useAgentSelectionStore.getState().selectedAgentId).toBe("help");
});
