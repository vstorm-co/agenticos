import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import {
  PRESENCE_REFRESH_MS,
  reachableFirst,
  usePeoplePresence,
  usePresence,
} from "./use-presence";
import type { PersonPresence } from "@/lib/presence-api";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";

const http = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("@/lib/api-client", () => ({ apiClient: http }));

let client: QueryClient;
function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const ANNA: PersonPresence = { user_id: "anna", state: "available" };
const KACPER: PersonPresence = {
  user_id: "kacper",
  state: "focus",
  until: "2026-12-09T14:00:00Z",
  text: null,
};

beforeEach(() => {
  vi.clearAllMocks();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  useOrgStore.setState({ activeOrgId: "org-1" });
  useAuthStore.setState({ sessionOwnerId: "me" });
  http.get.mockImplementation(async (_path: string, options: { params: [string, string][] }) => ({
    items: [ANNA, KACPER].filter((person) =>
      options.params.some(([, id]) => id === person.user_id),
    ),
  }));
});

describe("usePresence", () => {
  it("reads one person's presence in the active organization", async () => {
    const { result } = renderHook(() => usePresence("kacper"), { wrapper });

    await waitFor(() => expect(result.current).toEqual(KACPER));
    expect(client.getQueryData(qk.presence.person("org-1", "kacper", "me"))).toEqual(KACPER);
  });

  it("knows nothing about somebody outside the organization", async () => {
    const { result } = renderHook(() => usePresence("stranger"), { wrapper });

    await waitFor(() => expect(http.get).toHaveBeenCalled());
    expect(result.current).toBeNull();
  });

  it("asks nothing before an organization is chosen", async () => {
    useOrgStore.setState({ activeOrgId: null });

    const { result } = renderHook(() => usePresence("anna"), { wrapper });

    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(http.get).not.toHaveBeenCalled();
    expect(result.current).toBeNull();
  });

  it("asks again every minute, since going offline sends nothing", async () => {
    renderHook(() => usePresence("anna"), { wrapper });

    await waitFor(() => expect(http.get).toHaveBeenCalled());
    const query = client
      .getQueryCache()
      .find({ queryKey: qk.presence.person("org-1", "anna", "me") });
    expect(PRESENCE_REFRESH_MS).toBe(60_000);
    expect((query?.options as { refetchInterval?: number }).refetchInterval).toBe(
      PRESENCE_REFRESH_MS,
    );
  });

  it("is marked stale by an arrival of that one person", async () => {
    renderHook(() => usePresence("anna"), { wrapper });
    await waitFor(() => expect(http.get).toHaveBeenCalledTimes(1));

    await client.invalidateQueries({ queryKey: qk.presence.of("org-1", "anna") });

    await waitFor(() => expect(http.get).toHaveBeenCalledTimes(2));
  });
});

describe("usePeoplePresence", () => {
  it("reads a list of people in one request", async () => {
    const { result } = renderHook(() => usePeoplePresence(["anna", "kacper", "stranger"]), {
      wrapper,
    });

    await waitFor(() => expect(result.current.size).toBe(2));
    expect(result.current.get("anna")).toEqual(ANNA);
    expect(result.current.get("kacper")).toEqual(KACPER);
    expect(http.get).toHaveBeenCalledTimes(1);
  });
});

describe("reachableFirst", () => {
  it("puts the available people first and keeps everyone else's order", () => {
    const people = ["ola", "kacper", "anna", "ewa"];
    const presence = new Map<string, PersonPresence>([
      ["kacper", KACPER],
      ["anna", ANNA],
      ["ewa", { user_id: "ewa", state: "available" }],
    ]);

    expect(reachableFirst(people, (id) => id, presence)).toEqual(["anna", "ewa", "ola", "kacper"]);
  });
});
