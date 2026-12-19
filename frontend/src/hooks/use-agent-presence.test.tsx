import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import {
  PRESENCE_BUSY_MS,
  PRESENCE_IDLE_MS,
  pollEvery,
  useAgentPresence,
  useAnswerParkedRun,
  useSetAgentPin,
} from "./use-agent-presence";
import type { AgentPresence, PresenceState } from "@/lib/agent-presence-api";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";

const http = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), post: vi.fn() }));
vi.mock("@/lib/api-client", () => ({ apiClient: http }));

let client: QueryClient;
function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const agent = (state: PresenceState): AgentPresence => ({
  agent_id: "a1",
  name: "Legal",
  slug: "legal",
  has_avatar: false,
  avatar_color: null,
  draft: false,
  last_conversation_id: null,
  description: null,
  last_active_at: null,
  pinned: false,
  state,
  runs: [],
});

beforeEach(() => {
  vi.clearAllMocks();
  client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  useOrgStore.setState({ activeOrgId: "org-1" });
  useAuthStore.setState({ sessionOwnerId: "u-1" });
});

it("polls quickly while an agent works and slowly otherwise", () => {
  expect(pollEvery({ items: [agent("waiting"), agent("working")], total: 2 })).toBe(
    PRESENCE_BUSY_MS,
  );
  expect(pollEvery({ items: [agent("thinking")], total: 1 })).toBe(PRESENCE_BUSY_MS);
  expect(pollEvery({ items: [agent("waiting"), agent("done")], total: 2 })).toBe(PRESENCE_IDLE_MS);
  expect(pollEvery(undefined)).toBe(PRESENCE_IDLE_MS);
});

it("reads the caller's agents from the presence endpoint", async () => {
  http.get.mockResolvedValueOnce({ items: [agent("working")], total: 1 });
  const { result } = renderHook(() => useAgentPresence(), { wrapper });
  await waitFor(() => expect(result.current.data?.total).toBe(1));
  expect(http.get).toHaveBeenCalledWith("/agents/presence");
  expect(client.getQueryData(qk.agents.presence("org-1", "u-1"))).toEqual(result.current.data);
});

it("refuses an answer that does not match the contract", async () => {
  http.get.mockResolvedValueOnce({ items: [{ ...agent("idle"), state: "asleep" }], total: 1 });
  const { result } = renderHook(() => useAgentPresence(), { wrapper });
  await waitFor(() => expect(result.current.isError).toBe(true));
});

it("asks nothing before an organization is chosen", () => {
  useOrgStore.setState({ activeOrgId: null });
  renderHook(() => useAgentPresence(), { wrapper });
  expect(http.get).not.toHaveBeenCalled();
});

it("pins through the API and reads the list again", async () => {
  http.put.mockResolvedValueOnce(undefined);
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const { result } = renderHook(() => useSetAgentPin(), { wrapper });

  result.current.mutate({ agentId: "a1", pinned: true });

  await waitFor(() => expect(result.current.isSuccess).toBe(true));
  expect(http.put).toHaveBeenCalledWith("/agents/a1/pin", { pinned: true });
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ["agents", "presence"] });
});

it("answers a waiting run and reads the list again, once sent and once settled", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  http.post.mockResolvedValueOnce({});
  const { result } = renderHook(() => useAnswerParkedRun(), { wrapper });
  const responses = { q1: [{ selected: ["EU"], answer: "", skipped: false }] };

  await result.current.mutateAsync({ runId: "r 1", responses });
  vi.advanceTimersByTime(1_000);

  expect(http.post).toHaveBeenCalledWith("/runs/r%201/answers", { responses });
  expect(invalidate).toHaveBeenCalledTimes(2);
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ["agents", "presence"] });
  vi.useRealTimers();
});
