import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import {
  PRESENCE_REFRESH_MS,
  reachableFirst,
  usePeoplePresence,
  usePeoplePresenceRead,
  usePresence,
} from "./use-presence";
import type { PersonPresence } from "@/lib/presence-api";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";

const can = vi.hoisted(() => vi.fn());
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can }) }));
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
  can.mockReturnValue(true);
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

  it("reads my status without directory access", async () => {
    can.mockReturnValue(false);
    http.get.mockResolvedValueOnce({ items: [{ user_id: "me", state: "available" }] });
    const { result } = renderHook(() => usePresence("me"), { wrapper });
    await waitFor(() => expect(result.current?.state).toBe("available"));
    expect(http.get).toHaveBeenCalledWith("/me/status");
    expect(http.get).toHaveBeenCalledTimes(1);
  });

  it("drops cached colleagues and stops polling after losing directory access", async () => {
    client.setQueryData(qk.presence.person("org-1", "anna", "me"), ANNA);
    can.mockReturnValue(false);
    const { result } = renderHook(
      () => ({
        one: usePresence("anna"),
        many: usePeoplePresence(["anna"]),
        read: usePeoplePresenceRead(["anna"]),
      }),
      { wrapper },
    );
    expect(can).toHaveBeenCalledWith("members:view");
    expect(result.current.one).toBeNull();
    expect(result.current.many.size).toBe(0);
    expect(result.current.read.presence.size).toBe(0);
    expect(result.current.read.pending).toBe(false);
    await client.invalidateQueries();
    expect(http.get).not.toHaveBeenCalled();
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

describe("usePeoplePresenceRead", () => {
  it("says it is still asking, then who is where", async () => {
    const { result } = renderHook(() => usePeoplePresenceRead(["anna", "kacper"]), { wrapper });

    expect(result.current.pending).toBe(true);
    await waitFor(() => expect(result.current.pending).toBe(false));
    expect(result.current.failed).toBe(false);
    expect(result.current.presence).toEqual(
      new Map<string, PersonPresence>([
        ["anna", ANNA],
        ["kacper", KACPER],
      ]),
    );
  });

  it("says when it could not ask, and asks again on retry", async () => {
    // Kacper is already known and still fresh, so only Anna's read fails and only
    // hers is asked again.
    client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Infinity } },
    });
    client.setQueryData(qk.presence.person("org-1", "kacper", "me"), KACPER);
    http.get.mockRejectedValueOnce(new Error("offline"));
    const { result } = renderHook(() => usePeoplePresenceRead(["anna", "kacper"]), { wrapper });

    await waitFor(() => expect(result.current.failed).toBe(true));
    result.current.retry();

    await waitFor(() => expect(result.current.presence.get("anna")).toEqual(ANNA));
    expect(result.current.failed).toBe(false);
  });
});
