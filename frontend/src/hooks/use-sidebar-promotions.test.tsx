import { type ReactNode } from "react";
import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useAuthStore, useOrgStore } from "@/stores";
import { toast } from "sonner";
import { saveOnboarding, type Onboarding } from "@/lib/onboarding-api";
import { qk } from "@/lib/query-keys";
import {
  readSidebarPromotions,
  dismissDesktopPromotion,
  type SidebarPromotionsRead,
} from "@/lib/sidebar-promotions-api";
import { useSidebarPromotions } from "./use-sidebar-promotions";

const env = vi.hoisted(() => ({
  organization: "33333333-3333-4333-8333-333333333333" as string | null,
  native: false,
}));
vi.mock("./use-organizations", () => ({ useTenantId: () => env.organization }));
vi.mock("./use-shell", () => ({ useShell: () => (env.native ? { window: "main" } : null) }));
vi.mock("@/lib/sidebar-promotions-api", () => ({
  readSidebarPromotions: vi.fn(),
  dismissDesktopPromotion: vi.fn(),
}));
vi.mock("@/lib/onboarding-api", () => ({ saveOnboarding: vi.fn() }));
const actor = "11111111-1111-4111-8111-111111111111";
const owner = "22222222-2222-4222-8222-222222222222";
const organization = "33333333-3333-4333-8333-333333333333";
const otherActor = "44444444-4444-4444-8444-444444444444";
const otherOrg = "55555555-5555-4555-8555-555555555555";
function response(overrides: Partial<SidebarPromotionsRead> = {}): SidebarPromotionsRead {
  return {
    user_id: actor,
    organization_id: env.organization,
    server_time: "2026-11-29T10:00:00Z",
    refresh_at: null,
    items: [{ kind: "desktop" }],
    ...overrides,
  };
}
let cache: QueryClient;
let tasks: Array<() => void>;
function Wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={cache}>{children}</QueryClientProvider>;
}
async function begin() {
  await waitFor(() => expect(tasks.length).toBeGreaterThan(0));
  await act(async () => {
    tasks.splice(0).forEach((task) => task());
  });
}
beforeEach(() => {
  vi.clearAllMocks();
  env.organization = organization;
  env.native = false;
  cache = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  useAuthStore.setState({
    sessionOwnerId: owner,
    user: { id: actor, email: "reader@example.test", is_active: true, created_at: "2026-01-01" },
    isLoading: false,
  });
  useOrgStore.setState({ activeOrgId: organization });
  tasks = [];
  vi.spyOn(document, "readyState", "get").mockReturnValue("complete");
  vi.stubGlobal("scheduler", {
    postTask: (callback: () => void) =>
      new Promise<void>((resolve) =>
        tasks.push(() => {
          callback();
          resolve();
        }),
      ),
  });
  vi.mocked(readSidebarPromotions).mockImplementation(async () => response());
  vi.mocked(dismissDesktopPromotion).mockImplementation(async () => response({ items: [] }));
});
afterEach(() => {
  cache.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
it("waits for document load and a background turn before the single server decision", async () => {
  vi.spyOn(document, "readyState", "get").mockReturnValue("loading");
  const { result } = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  expect(result.current.data).toBeUndefined();
  expect(readSidebarPromotions).not.toHaveBeenCalled();
  expect(tasks).toHaveLength(0);
  act(() => window.dispatchEvent(new Event("load")));
  expect(readSidebarPromotions).not.toHaveBeenCalled();
  await begin();
  await waitFor(() => expect(result.current.data?.items).toEqual([{ kind: "desktop" }]));
  expect(readSidebarPromotions).toHaveBeenCalledExactlyOnceWith(
    organization,
    "desktop-browser",
    expect.any(AbortSignal),
  );
});
it("lets initial critical page reads finish before scheduling optional notices", async () => {
  const critical = Promise.withResolvers<string>();
  const loading = cache.fetchQuery({
    queryKey: ["critical-page"],
    queryFn: () => critical.promise,
  });
  const { result } = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  expect(tasks).toHaveLength(0);
  await act(async () => {
    critical.resolve("ready");
    await loading;
  });
  await begin();
  await waitFor(() => expect(result.current.data).toBeDefined());
});
it("never substitutes desktop eligibility for a failed or pending server read", async () => {
  const pending = Promise.withResolvers<SidebarPromotionsRead>();
  vi.mocked(readSidebarPromotions).mockReturnValue(pending.promise);
  const { result } = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  await begin();
  expect(result.current.data).toBeUndefined();
  await act(async () => pending.reject(new Error("Unavailable")));
  await waitFor(() => expect(result.current.error).not.toBeNull());
  expect(result.current.data).toBeUndefined();
});
it("ignores browser-stored cooldowns and waits for confirmed server dismissal", async () => {
  localStorage.setItem(`desktop-install:${actor}`, String(Date.now() + 100000000000));
  const pending = Promise.withResolvers<SidebarPromotionsRead>();
  vi.mocked(dismissDesktopPromotion).mockReturnValue(pending.promise);
  const { result } = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  await begin();
  await waitFor(() => expect(result.current.data?.items).toEqual([{ kind: "desktop" }]));
  const storage = vi.spyOn(Storage.prototype, "setItem");
  act(() => result.current.dismissDesktop());
  await waitFor(() => expect(result.current.dismissingDesktop).toBe(true));
  expect(result.current.data?.items).toEqual([{ kind: "desktop" }]);
  expect(dismissDesktopPromotion).toHaveBeenCalledExactlyOnceWith(organization, "desktop-browser");
  vi.mocked(readSidebarPromotions).mockResolvedValue(response({ items: [] }));
  await act(async () => pending.resolve(response({ items: [] })));
  await waitFor(() => expect(result.current.data?.items).toEqual([]));
  expect(storage).not.toHaveBeenCalled();
});
it("discards stale decisions across organizations and invalidates the account's other client caches after dismissal", async () => {
  const otherKey = qk.sidebarPromotions.scope(owner, actor, otherOrg, "native");
  cache.setQueryData(otherKey, response({ organization_id: otherOrg }));
  const { result } = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  await begin();
  await waitFor(() => expect(result.current.data).toBeDefined());
  vi.mocked(readSidebarPromotions).mockResolvedValue(response({ items: [] }));
  act(() => result.current.dismissDesktop());
  await waitFor(() => expect(result.current.data?.items).toEqual([]));
  expect(cache.getQueryData(otherKey)).toBeUndefined();
});
it("does not expose a late read or mutation result to another signed-in identity", async () => {
  const pending = Promise.withResolvers<SidebarPromotionsRead>();
  vi.mocked(readSidebarPromotions)
    .mockReturnValueOnce(pending.promise)
    .mockResolvedValue(response({ user_id: otherActor, items: [] }));
  const hook = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  await begin();
  act(() =>
    useAuthStore.setState({
      user: {
        id: otherActor,
        email: "other@example.test",
        is_active: true,
        created_at: "2026-01-01",
      },
    }),
  );
  expect(hook.result.current.data).toBeUndefined();
  await act(async () => pending.resolve(response()));
  expect(hook.result.current.data).toBeUndefined();
  await begin();
  await waitFor(() => expect(hook.result.current.data?.user_id).toBe(otherActor));
  expect(hook.result.current.data?.items).toEqual([]);
});
it("retains a no-organization deployment card and passes native device facts to the server", async () => {
  env.organization = null;
  env.native = true;
  useOrgStore.setState({ activeOrgId: null });
  vi.mocked(readSidebarPromotions).mockResolvedValue(
    response({
      organization_id: null,
      items: [{ kind: "onboarding", scope: "deployment", snooze_days: 1 }],
    }),
  );
  const { result } = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  await begin();
  await waitFor(() => expect(result.current.data?.items[0]?.kind).toBe("onboarding"));
  expect(readSidebarPromotions).toHaveBeenCalledExactlyOnceWith(
    null,
    "native",
    expect.any(AbortSignal),
  );
});
it("rejects a response belonging to a different organization", async () => {
  vi.mocked(readSidebarPromotions).mockResolvedValue(response({ organization_id: otherOrg }));
  const { result } = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  await begin();
  await waitFor(() => expect(result.current.error).not.toBeNull());
  expect(result.current.data).toBeUndefined();
});
it("uses a cancellable timeout when the scheduling API is unavailable", async () => {
  vi.stubGlobal("scheduler", undefined);
  const { result } = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  await waitFor(() => expect(result.current.data).toBeDefined());
});

it("cancels a queued background decision when the identity changes before it runs", async () => {
  const view = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  await waitFor(() => expect(tasks).toHaveLength(1));
  const oldTask = tasks.shift();
  act(() =>
    useAuthStore.setState({
      user: {
        id: otherActor,
        email: "other@example.test",
        is_active: true,
        created_at: "2026-01-01",
      },
    }),
  );
  act(() => oldTask?.());
  expect(readSidebarPromotions).not.toHaveBeenCalled();
  vi.mocked(readSidebarPromotions).mockResolvedValue(response({ user_id: otherActor, items: [] }));
  await begin();
  await waitFor(() => expect(view.result.current.data?.user_id).toBe(otherActor));
});
it("ignores cached background polling when deciding that the initial page is ready", async () => {
  cache.setQueryData(["cached-background"], "prior");
  const pending = Promise.withResolvers<string>();
  const loading = cache.fetchQuery({
    queryKey: ["cached-background"],
    queryFn: () => pending.promise,
    staleTime: 0,
  });
  const { result } = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  await begin();
  await waitFor(() => expect(result.current.data).toBeDefined());
  await act(async () => {
    pending.resolve("next");
    await loading;
  });
});
it("rechecks expiry against the response clock and never locally invents an eligible card", async () => {
  const pending = Promise.withResolvers<SidebarPromotionsRead>();
  vi.mocked(readSidebarPromotions)
    .mockResolvedValueOnce(
      response({
        items: [],
        server_time: "2030-01-01T00:00:00Z",
        refresh_at: "2030-01-01T00:01:00Z",
      }),
    )
    .mockReturnValueOnce(pending.promise);
  const timers = vi.spyOn(window, "setTimeout");
  const { result } = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  await begin();
  await waitFor(() => expect(result.current.data?.items).toEqual([]));
  const handler = timers.mock.calls.find((call) => call[1] === 60_000)?.[0];
  if (typeof handler !== "function") throw new Error("Expected a server-clock refresh");
  act(() => {
    Reflect.apply(handler, window, []);
  });
  await waitFor(() => expect(readSidebarPromotions).toHaveBeenCalledTimes(2));
  expect(result.current.data?.items).toEqual([]);
  await act(async () => pending.resolve(response()));
  await waitFor(() => expect(result.current.data?.items).toEqual([{ kind: "desktop" }]));
});

it("cancels stale account reads before dismissal and cannot resurrect cards during other-organization reset", async () => {
  const currentKey = qk.sidebarPromotions.scope(owner, actor, organization, "desktop-browser");
  const otherKey = qk.sidebarPromotions.scope(owner, actor, otherOrg, "native");
  const staleCurrent = Promise.withResolvers<SidebarPromotionsRead>();
  const staleOther = Promise.withResolvers<SidebarPromotionsRead>();
  const saved = Promise.withResolvers<SidebarPromotionsRead>();
  const reset = Promise.withResolvers<void>();
  const { result } = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  await begin();
  await waitFor(() => expect(result.current.data).toBeDefined());
  cache.setQueryData(otherKey, response({ organization_id: otherOrg }));
  let currentSignal: AbortSignal | undefined;
  let otherSignal: AbortSignal | undefined;
  vi.mocked(readSidebarPromotions).mockImplementationOnce(async (_org, _client, signal) => {
    currentSignal = signal;
    return staleCurrent.promise;
  });
  const currentRead = cache.refetchQueries({ queryKey: currentKey, exact: true });
  const otherRead = cache
    .fetchQuery({
      queryKey: otherKey,
      queryFn: ({ signal }) => {
        otherSignal = signal;
        return staleOther.promise;
      },
    })
    .catch(() => undefined);
  await waitFor(() => expect(currentSignal).toBeDefined());
  vi.mocked(dismissDesktopPromotion).mockImplementation(async () => {
    expect(currentSignal?.aborted).toBe(true);
    expect(otherSignal?.aborted).toBe(true);
    return saved.promise;
  });
  vi.spyOn(cache, "resetQueries").mockReturnValueOnce(reset.promise);
  act(() => result.current.dismissDesktop());
  await waitFor(() => expect(dismissDesktopPromotion).toHaveBeenCalled());
  vi.mocked(readSidebarPromotions).mockResolvedValue(response({ items: [] }));
  await act(async () => saved.resolve(response({ items: [] })));
  await waitFor(() => expect(result.current.data?.items).toEqual([]));
  await act(async () => {
    staleCurrent.resolve(response());
    staleOther.resolve(response({ organization_id: otherOrg }));
    await Promise.all([currentRead, otherRead]);
  });
  expect(result.current.data?.items).toEqual([]);
  expect(cache.getQueryData<SidebarPromotionsRead>(currentKey)?.items).toEqual([]);
  await act(async () => reset.resolve());
  await waitFor(() => expect(result.current.dismissingDesktop).toBe(false));
  expect(result.current.data?.items).toEqual([]);
});

it("falls back to a timeout when background scheduling rejects", async () => {
  vi.stubGlobal("scheduler", {
    postTask: vi.fn().mockRejectedValue(new Error("scheduler unavailable")),
  });
  const { result } = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  await waitFor(() => expect(result.current.data).toBeDefined());
  expect(readSidebarPromotions).toHaveBeenCalledOnce();
});
it("refuses a decision while the organization store and tenant context disagree", async () => {
  useOrgStore.setState({ activeOrgId: otherOrg });
  const { result } = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  await begin();
  await waitFor(() => expect(result.current.error).not.toBeNull());
  expect(readSidebarPromotions).not.toHaveBeenCalled();
});
it("refuses a dismissal retained from another organization before sending it", async () => {
  const { result } = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  await begin();
  await waitFor(() => expect(result.current.data).toBeDefined());
  const dismiss = result.current.dismissDesktop;
  act(() => useOrgStore.setState({ activeOrgId: otherOrg }));
  act(() => dismiss());
  await waitFor(() => expect(result.current.dismissingDesktop).toBe(false));
  expect(dismissDesktopPromotion).not.toHaveBeenCalled();
});
it("reports a current dismissal failure without removing the server's card", async () => {
  const error = vi.spyOn(toast, "error");
  vi.mocked(dismissDesktopPromotion).mockRejectedValue(new Error("Save unavailable"));
  const { result } = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  await begin();
  await waitFor(() => expect(result.current.data).toBeDefined());
  act(() => result.current.dismissDesktop());
  await waitFor(() => expect(error).toHaveBeenCalledWith("Save unavailable"));
  expect(result.current.data?.items).toEqual([{ kind: "desktop" }]);
});
it("snoozes onboarding in the current organization and publishes the confirmed state", async () => {
  const saved: Onboarding = {
    organization_id: organization,
    organization_name: "Demo",
    goal: null,
    dismissed: true,
    completed: false,
    snoozed_until: null,
    setup_agent: null,
    can_prepare: true,
    can_configure_model: true,
    support_email: null,
    agents: [],
    latest_conversation_id: null,
    latest_completed_at: null,
    has_result: false,
    has_activity: false,
  };
  vi.mocked(saveOnboarding).mockResolvedValue(saved);
  const { result } = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  await begin();
  await waitFor(() => expect(result.current.data).toBeDefined());
  act(() => result.current.dismissOnboarding());
  await waitFor(() =>
    expect(cache.getQueryData(qk.onboarding.state(actor, organization))).toEqual(saved),
  );
  expect(saveOnboarding).toHaveBeenCalledExactlyOnceWith({ dismissed: true }, organization);
  await waitFor(() => expect(result.current.dismissingOnboarding).toBe(false));
});
it("refuses organization onboarding dismissal without an organization", async () => {
  env.organization = null;
  useOrgStore.setState({ activeOrgId: null });
  const { result } = renderHook(() => useSidebarPromotions(), { wrapper: Wrapper });
  await begin();
  await waitFor(() => expect(result.current.data).toBeDefined());
  act(() => result.current.dismissOnboarding());
  await waitFor(() => expect(result.current.onboardingError).toBe(true));
  expect(saveOnboarding).not.toHaveBeenCalled();
});
