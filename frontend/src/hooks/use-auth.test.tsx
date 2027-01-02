import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";

import {
  LOGOUT_DEADLINE_MS,
  SIGN_IN_TIMEOUT_MS,
  readSession,
  useAdoptSession,
  useAuth,
  useReauthenticate,
} from "./use-auth";
import { SessionChangedError } from "@/lib/api-error";
import { apiClient, ApiError } from "@/lib/api-client";
import { ROUTES } from "@/lib/constants";
import { invokeShell } from "@/lib/desktop/shell";
import { useAuthStore, useConversationStore, useOfflineStore, useOrgStore } from "@/stores";
import type { User } from "@/types";
import type { ReactNode } from "react";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn() } };
});
vi.mock("@/lib/desktop/shell", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/desktop/shell")>()),
  invokeShell: vi.fn().mockResolvedValue(null),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

// Whether this console keeps a copy on the device - the apps do, a tab does not.
const device = vi.hoisted(() => ({ keepsCopy: false }));
vi.mock("@/lib/offline/device-cache", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/offline/device-cache")>()),
  offlineAvailable: () => device.keepsCopy,
}));

const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

/**
 * A client per test, reachable from the test body.
 *
 * `useAuth` empties it as a session begins and as one ends, so the assertions
 * about that need to hold the same instance the hook was handed.
 */
let client: QueryClient;

function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function user(overrides: Partial<User> = {}): User {
  return {
    id: "u-1",
    email: "kacper@example.com",
    is_active: true,
    created_at: "2026-07-01T00:00:00Z",
    ...overrides,
  } as User;
}

/**
 * Every test starts from a signed-out session with the module's own state released.
 *
 * `useAuth` keeps three things at module scope - whether `/auth/me` has already
 * run, the in-flight promise, and the token-refresh interval - so that one page
 * load makes one request however many components mount the hook. `logout` is what
 * releases all three, which makes it the honest way to reset between tests:
 * re-importing the module would give the hook a different store and a different
 * `ApiError` class than the ones asserted on here.
 */
beforeEach(async () => {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  vi.mocked(apiClient.get).mockResolvedValue(user());
  vi.mocked(apiClient.post).mockResolvedValue({});
  const { result, unmount } = renderHook(() => useAuth(), { wrapper });
  await act(async () => {
    // Settle the mount-time identity read before simulating a user signing out.
    await readSession();
    await result.current.logout();
  });
  unmount();
  useAuthStore.setState({
    user: null,
    isAuthenticated: false,
    isLoading: false,
    accessToken: null,
  });
  vi.clearAllMocks();
  vi.mocked(apiClient.get).mockResolvedValue(user());
  vi.mocked(apiClient.post).mockResolvedValue({});
});

afterEach(() => {
  delete window.__AGENTICOS_SHELL__;
  vi.useRealTimers();
  // `clearAllMocks` in beforeEach clears calls but does not undo a `spyOn`;
  // without this, a test that spies on `window.location` freezes it for
  // every test after it.
  vi.restoreAllMocks();
});

describe("checking the session on load", () => {
  it("reads /auth/me and adopts the user", async () => {
    const { result } = renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(result.current.isAuthenticated).toBe(true));
    expect(apiClient.get).toHaveBeenCalledWith("/auth/me");
  });

  it("keeps the access token out of the user object", async () => {
    // The token arrives in the body because the cookie is httpOnly, and it is
    // what the websocket authenticates with - but it is not a field of the user.
    vi.mocked(apiClient.get).mockResolvedValue({ ...user(), access_token: "t-1" });

    const { result } = renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(useAuthStore.getState().accessToken).toBe("t-1"));
    expect(result.current.user).not.toHaveProperty("access_token");
  });

  it("has no token when the session came back without one", async () => {
    renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(useAuthStore.getState().user).not.toBeNull());
    expect(useAuthStore.getState().accessToken).toBeNull();
  });

  it("asks once however many components mount the hook", async () => {
    // Six panels on one page used to mean six `/auth/me` requests.

    renderHook(() => useAuth(), { wrapper });
    renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(true));
    renderHook(() => useAuth(), { wrapper });

    expect(apiClient.get).toHaveBeenCalledTimes(1);
  });

  it("shares the read the auth guard already has on its way", async () => {
    // On a cold load the guard and `useAuth` both start before the persisted
    // store says anybody is signed in, and each used to send its own request.
    const guards = readSession();
    renderHook(() => useAuth(), { wrapper });

    await expect(guards).resolves.toMatchObject({ id: "u-1" });
    await waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(true));
    expect(apiClient.get).toHaveBeenCalledTimes(1);
  });

  it("asks again once the shared read has answered", async () => {
    await readSession();
    await readSession();

    expect(apiClient.get).toHaveBeenCalledTimes(2);
  });

  it("does not ask again for a session the auth guard has just adopted", async () => {
    // The guard reads `/auth/me` before the dashboard mounts, and `useAuth`
    // then read it again: two requests for one identity on every page load.
    const { result: adopt } = renderHook(() => useAdoptSession(), { wrapper });
    act(() => adopt.current(user(), "t-1"));

    renderHook(() => useAuth(), { wrapper });

    expect(apiClient.get).not.toHaveBeenCalled();
    expect(useAuthStore.getState().accessToken).toBe("t-1");
  });

  it("clears a persisted session the server no longer honours", async () => {
    useAuthStore.setState({ user: user(), isAuthenticated: true, accessToken: "stale" });
    vi.mocked(apiClient.get).mockRejectedValue(new ApiError(401, "Token expired"));

    renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(false));
    expect(useAuthStore.getState().accessToken).toBeNull();
  });
});

describe("checking the session without a network (#2097)", () => {
  afterEach(() => {
    device.keepsCopy = false;
  });

  it.each([new TypeError("Failed to fetch"), new DOMException(undefined, "TimeoutError")])(
    "keeps the app signed in after %s and checks again when the network returns",
    async (failure) => {
      device.keepsCopy = true;
      useAuthStore.setState({ user: user(), isAuthenticated: true, isLoading: true });
      vi.mocked(apiClient.get).mockRejectedValueOnce(failure);

      renderHook(() => useAuth(), { wrapper });

      await waitFor(() => expect(useAuthStore.getState().isLoading).toBe(false));
      expect(useAuthStore.getState().isAuthenticated).toBe(true);
      expect(useAuthStore.getState().user?.id).toBe("u-1");

      vi.mocked(apiClient.get).mockRejectedValueOnce(new ApiError(401, "Token expired"));
      act(() => {
        window.dispatchEvent(new Event("online"));
      });
      await waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(false));
    },
  );

  it.each([429, 500, 502, 503])(
    "keeps the desktop account after a %i and restores it on focus",
    async (status) => {
      device.keepsCopy = true;
      useAuthStore.setState({ user: user(), isAuthenticated: true, isLoading: true });
      vi.mocked(apiClient.get).mockRejectedValueOnce(new ApiError(status, "Server unavailable"));
      renderHook(() => useAuth(), { wrapper });
      await waitFor(() => expect(useAuthStore.getState().isLoading).toBe(false));
      expect(useAuthStore.getState().isAuthenticated).toBe(true);
      expect(useAuthStore.getState().user?.id).toBe("u-1");
      vi.mocked(apiClient.get).mockResolvedValueOnce({ ...user(), access_token: "restored" });
      act(() => window.dispatchEvent(new Event("focus")));
      await waitFor(() => expect(useAuthStore.getState().accessToken).toBe("restored"));
      expect(useAuthStore.getState().isAuthenticated).toBe(true);
    },
  );

  it("checks again once the server answers, which the browser does not announce", async () => {
    device.keepsCopy = true;
    useAuthStore.setState({ user: user(), isAuthenticated: true, isLoading: true });
    vi.mocked(apiClient.get).mockRejectedValueOnce(new TypeError("Failed to fetch"));
    renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(useAuthStore.getState().isLoading).toBe(false));

    vi.mocked(apiClient.get).mockResolvedValueOnce({ ...user(), access_token: "restored" });
    act(() => useOfflineStore.getState().servedFromDevice(new Date()));
    expect(useAuthStore.getState().accessToken).toBeNull();
    act(() => useOfflineStore.getState().backOnline());
    await waitFor(() => expect(useAuthStore.getState().accessToken).toBe("restored"));
  });

  it("signs a browser tab out as before, since it keeps nothing to read", async () => {
    useAuthStore.setState({ user: user(), isAuthenticated: true });
    vi.mocked(apiClient.get).mockRejectedValue(new TypeError("Failed to fetch"));

    renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(false));
  });

  it("does not sign in nobody: with no account kept, a failed check is a signed-out one", async () => {
    device.keepsCopy = true;
    vi.mocked(apiClient.get).mockRejectedValue(new TypeError("Failed to fetch"));

    renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(useAuthStore.getState().isLoading).toBe(false));
    expect(useAuthStore.getState().isAuthenticated).toBe(false);
  });
});

describe("signing in", () => {
  it("starts the session on an empty cache", async () => {
    // The query cache holds whoever was here last: their conversations, their
    // agents, the device names and IP addresses on their profile. A session
    // that ended without a logout - an expired cookie, a failed refresh - would
    // otherwise leave all of it to be served to the account that signs in next.
    // A session that ended without a logout - an expired cookie, a closed
    // laptop - so the browser still holds the account that filled it.
    useAuthStore.getState().setSessionOwnerId("u-1");
    client.setQueryData(["sessions", "list", 0], { items: [{ ip_address: "10.0.0.1" }] });
    useConversationStore.getState().setCurrentConversationId("c-1");
    vi.mocked(apiClient.post).mockResolvedValue({
      user: user({ id: "u-2" }),
      access_token: "t-2",
      message: "ok",
    });
    const { result } = renderHook(() => useAuth(), { wrapper });

    await act(async () => {
      await result.current.login({ email: "b@example.com", password: "pw" });
    });

    expect(client.getQueryData(["sessions", "list", 0])).toBeUndefined();
    expect(useConversationStore.getState().currentConversationId).toBeNull();
  });

  it("empties a cache nobody is recorded as owning", async () => {
    // A refused token refresh calls the store's `logout` directly: no owner
    // recorded, and the whole cache still there. "Nobody owns this" is not the
    // same as "there is nothing here".
    client.setQueryData(["sessions", "list", 0], { items: [{ ip_address: "10.0.0.1" }] });
    expect(useAuthStore.getState().sessionOwnerId).toBeNull();
    vi.mocked(apiClient.post).mockResolvedValue({
      user: user({ id: "u-4" }),
      access_token: "t-4",
      message: "ok",
    });
    const { result } = renderHook(() => useAuth(), { wrapper });

    await act(async () => {
      await result.current.login({ email: "d@example.com", password: "pw" });
    });

    expect(client.getQueryData(["sessions", "list", 0])).toBeUndefined();
  });

  it("re-reads the account after a flow that hands back no user", async () => {
    // The magic link answers with tokens only, and the auth check runs once per
    // page load - so a tab that had already asked kept the previous account
    // while every request authenticated as the new one.
    useAuthStore.getState().setSessionOwnerId("u-1");
    client.setQueryData(["sessions", "list", 0], { items: [{ ip_address: "10.0.0.1" }] });
    vi.mocked(apiClient.get).mockResolvedValue(user({ id: "u-5" }));
    const { result } = renderHook(() => useReauthenticate(), { wrapper });

    await act(async () => {
      await result.current();
    });

    expect(useAuthStore.getState().user?.id).toBe("u-5");
    expect(client.getQueryData(["sessions", "list", 0])).toBeUndefined();
  });

  it("leaves a transient auth failure alone", async () => {
    // `/auth/me` answering 502 nulls the user, which is not somebody else
    // arriving. Treating it as one would cost the person still signed in their
    // selected organization and agent on a bad network.
    useAuthStore.getState().setSessionOwnerId("u-1");
    client.setQueryData(["sessions", "list", 0], { items: [] });
    vi.mocked(apiClient.get).mockRejectedValue(new Error("502"));

    renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(false));
    expect(client.getQueryData(["sessions", "list", 0])).toEqual({ items: [] });
    expect(useAuthStore.getState().sessionOwnerId).toBe("u-1");
  });

  it("keeps the cache when the same account comes back", async () => {
    // The other half of keying on identity: a page reload adopts the persisted
    // user again, and treating that as a change of account would empty the
    // selected organization and agent on every refresh.
    vi.mocked(apiClient.post).mockResolvedValue({
      user: user(),
      access_token: "t-1",
      message: "ok",
    });
    const { result } = renderHook(() => useAuth(), { wrapper });
    await act(async () => {
      await result.current.login({ email: "kacper@example.com", password: "pw" });
    });
    client.setQueryData(["sessions", "list", 0], { items: [] });

    await act(async () => {
      await result.current.login({ email: "kacper@example.com", password: "pw" });
    });

    expect(client.getQueryData(["sessions", "list", 0])).toEqual({ items: [] });
  });

  it("empties the previous account on a sign-in that never calls login", async () => {
    // OAuth exchanges its code and adopts the session itself. Signing in
    // through Google is still signing in, and used to skip the cleanup.
    useAuthStore.getState().setSessionOwnerId("u-1");
    client.setQueryData(["sessions", "list", 0], { items: [{ ip_address: "10.0.0.1" }] });
    const { result } = renderHook(() => useAdoptSession(), { wrapper });

    act(() => result.current(user({ id: "u-3" }), "t-3"));

    expect(client.getQueryData(["sessions", "list", 0])).toBeUndefined();
    expect(useAuthStore.getState().user?.id).toBe("u-3");
  });

  it("adopts the user and the token the login answered with", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({
      user: user(),
      access_token: "t-1",
      message: "ok",
    });
    const { result } = renderHook(() => useAuth(), { wrapper });

    await act(async () => {
      await result.current.login({ email: "kacper@example.com", password: "secret" });
    });

    expect(apiClient.post).toHaveBeenCalledWith(
      "/auth/login",
      { email: "kacper@example.com", password: "secret" },
      // Bounded, so a request a dead connection swallows ends in an error the
      // form can show instead of a spinner nobody can stop.
      { signal: expect.any(AbortSignal) },
    );
    expect(useAuthStore.getState().accessToken).toBe("t-1");
  });

  it("keeps a sign-in that a slower, older session check answers after", async () => {
    // After an idle tab is reloaded its /auth/me can still be on the wire, over a
    // slow VPN, when the person signs in. Its "nobody is signed in" used to land
    // afterwards and put the account that had just arrived back on the login page.
    let answer!: (reason: unknown) => void;
    vi.mocked(apiClient.get).mockReturnValue(
      new Promise((_, reject) => {
        answer = reject;
      }),
    );
    vi.mocked(apiClient.post).mockResolvedValue({ user: user(), access_token: "t-new" });
    const { result } = renderHook(() => useAuth(), { wrapper });

    await act(async () => {
      await result.current.login({ email: "kacper@example.com", password: "secret" });
    });
    await act(async () => {
      answer(new ApiError(401, "Not authenticated"));
    });

    expect(useAuthStore.getState().isAuthenticated).toBe(true);
    expect(useAuthStore.getState().user?.id).toBe("u-1");
    expect(useAuthStore.getState().accessToken).toBe("t-new");
  });

  it("lands an app admin and an ordinary member on the same dashboard", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({
      user: user({ is_app_admin: true } as Partial<User>),
      access_token: "t-1",
      message: "ok",
    });
    const { result } = renderHook(() => useAuth(), { wrapper });

    await act(async () => {
      await result.current.login({ email: "a@example.com", password: "x" });
    });
    expect(push).toHaveBeenLastCalledWith(ROUTES.CHAT);

    vi.mocked(apiClient.post).mockResolvedValue({ user: user(), access_token: "t", message: "ok" });
    await act(async () => {
      await result.current.login({ email: "b@example.com", password: "x" });
    });
    expect(push).toHaveBeenLastCalledWith(ROUTES.CHAT);
  });

  it("resumes the deep link the visitor was headed to", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ user: user(), access_token: "t", message: "ok" });
    const { result } = renderHook(() => useAuth(), { wrapper });

    await act(async () => {
      await result.current.login({ email: "a@example.com", password: "x" }, "/agents/a-1?tab=spec");
    });

    expect(push).toHaveBeenLastCalledWith("/agents/a-1?tab=spec");
  });

  it("resumes a deep link with a fragment by document navigation, not the router", async () => {
    // The router cannot be trusted with a fragment: a soft navigation lands on
    // /path#x#x in a production build (next@16.2 segment cache), so the
    // fragment case must leave the SPA and load the document.
    const assign = vi.fn();
    vi.spyOn(window, "location", "get").mockReturnValue({
      ...window.location,
      assign,
    } as unknown as Location);
    vi.mocked(apiClient.post).mockResolvedValue({ user: user(), access_token: "t", message: "ok" });
    const { result } = renderHook(() => useAuth(), { wrapper });

    await act(async () => {
      await result.current.login({ email: "a@example.com", password: "x" }, "/agents/a-1#monthly");
    });

    expect(assign).toHaveBeenCalledWith("/agents/a-1#monthly");
    expect(push).not.toHaveBeenCalledWith("/agents/a-1#monthly");
  });

  it("refuses a returnTo that leaves the origin", async () => {
    // ?returnTo= arrives in the URL, so anybody can mint a login link with it;
    // honouring an off-origin value would turn the form into an open redirect.
    vi.mocked(apiClient.post).mockResolvedValue({ user: user(), access_token: "t", message: "ok" });
    const { result } = renderHook(() => useAuth(), { wrapper });

    await act(async () => {
      await result.current.login({ email: "a@example.com", password: "x" }, "//evil.example/a");
    });

    expect(push).toHaveBeenLastCalledWith(ROUTES.CHAT);
  });

  it("does not ask who is signed in after a login that just said so", async () => {
    // The login response carries the user and the token; a follow-up `/auth/me`
    // would be a second round trip for what is already in hand.
    vi.mocked(apiClient.post).mockResolvedValue({ user: user(), access_token: "t", message: "ok" });
    const { result } = renderHook(() => useAuth(), { wrapper });
    await act(async () => {
      await result.current.login({ email: "a@example.com", password: "x" });
    });
    vi.mocked(apiClient.get).mockClear();

    renderHook(() => useAuth(), { wrapper });

    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("stops loading and lets a refused login through to the form", async () => {
    // The form puts "Incorrect email or password" beside the fields; swallowing it
    // would leave a spinner and no explanation.
    vi.mocked(apiClient.post).mockRejectedValue(new ApiError(401, "Incorrect email or password"));
    const { result } = renderHook(() => useAuth(), { wrapper });

    await expect(
      result.current.login({ email: "a@example.com", password: "wrong" }),
    ).rejects.toThrow("Incorrect email or password");
    await waitFor(() => expect(useAuthStore.getState().isLoading).toBe(false));
  });

  it("signs in through the directory the same way, with a username", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ user: user(), access_token: "t-d" });
    const { result } = renderHook(() => useAuth(), { wrapper });

    await act(async () => {
      await result.current.loginWithDirectory({ username: "jdoe", password: "pw" }, "/agents");
    });

    expect(apiClient.post).toHaveBeenCalledWith(
      "/auth/ldap/login",
      { username: "jdoe", password: "pw" },
      { signal: expect.any(AbortSignal) },
    );
    expect(useAuthStore.getState().accessToken).toBe("t-d");
    expect(push).toHaveBeenLastCalledWith("/agents");
  });

  it("names the staged invitation's flow on a directory sign-in, which may create the account", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ user: user(), access_token: "t-d" });
    const { result } = renderHook(() => useAuth(), { wrapper });

    await act(async () => {
      await result.current.loginWithDirectory(
        { username: "jdoe", password: "pw" },
        null,
        "0123456789abcdef0123456789abcdef",
      );
    });

    expect(apiClient.post).toHaveBeenCalledWith(
      "/auth/ldap/login?flow=0123456789abcdef0123456789abcdef",
      { username: "jdoe", password: "pw" },
      { signal: expect.any(AbortSignal) },
    );
  });

  it.each([null, "/invitations/pending?flow=0123456789abcdef0123456789abcdef"])(
    "starts a new directory account in onboarding, or first in the invitation %s",
    async (returnTo) => {
      vi.mocked(apiClient.post).mockResolvedValue({
        user: user(),
        access_token: "t-new",
        is_new_user: true,
      });
      const { result } = renderHook(() => useAuth(), { wrapper });
      await act(async () => {
        await result.current.loginWithDirectory({ username: "jdoe", password: "pw" }, returnTo);
      });
      expect(push).toHaveBeenLastCalledWith(
        returnTo
          ? "/invitations/pending?flow=0123456789abcdef0123456789abcdef"
          : "/onboarding?welcome=1&entry=account",
      );
    },
  );

  it("registers without signing anybody in", async () => {
    // Registration may need a verification step, so it does not touch the session.
    vi.mocked(apiClient.post).mockResolvedValue({ id: "u-2", email: "new@example.com" });
    const { result } = renderHook(() => useAuth(), { wrapper });

    const registered = await result.current.register({
      email: "new@example.com",
      password: "secret123",
    });

    expect(apiClient.post).toHaveBeenCalledWith("/auth/register", {
      email: "new@example.com",
      password: "secret123",
    });
    expect(registered).toEqual({ id: "u-2", email: "new@example.com" });
    // Nobody was signed in as the new account: the session is still whoever
    // `/auth/me` answered with on mount.
    expect(useAuthStore.getState().user?.email).toBe("kacper@example.com");
  });

  it("names the staged invitation's flow on a registration reached through one (#1414)", async () => {
    // The register proxy forwards that flow's httpOnly handle for the sign-up
    // admission; the body itself carries no token and no handle.
    vi.mocked(apiClient.post).mockResolvedValue({ id: "u-3", email: "invited@example.com" });
    const { result } = renderHook(() => useAuth(), { wrapper });

    await result.current.register(
      { email: "invited@example.com", password: "secret123" },
      "0123456789abcdef0123456789abcdef",
    );

    expect(apiClient.post).toHaveBeenCalledWith(
      "/auth/register?flow=0123456789abcdef0123456789abcdef",
      { email: "invited@example.com", password: "secret123" },
    );
  });
});

describe("signing out", () => {
  it("reports native cleanup failure without claiming success", async () => {
    window.__AGENTICOS_SHELL__ = {
      platform: "ios",
      version: "1.31.0",
      window: "main",
      vibrancy: false,
    };
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.isAuthenticated).toBe(true));
    vi.mocked(invokeShell).mockRejectedValueOnce(new Error("native unavailable"));
    const warning = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    vi.mocked(toast.success).mockClear();
    await act(async () => {
      await result.current.logout();
    });
    expect(toast.error).toHaveBeenCalledWith(
      "Signed out, but the app could not clear local access.",
    );
    expect(toast.success).not.toHaveBeenCalled();
    expect(useAuthStore.getState().isAuthenticated).toBe(false);
    expect(push).toHaveBeenCalledWith(ROUTES.LOGIN);
    warning.mockRestore();
  });

  it.each([
    ["ios", "clear_push_session"],
    ["android", "clear_push_session"],
    ["macos", "device_unlink"],
  ])("clears native account state on %s", async (platform, command) => {
    window.__AGENTICOS_SHELL__ = { platform, version: "1.31.0", window: "main", vibrancy: false };
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.isAuthenticated).toBe(true));
    await act(async () => {
      await result.current.logout();
    });
    expect(invokeShell).toHaveBeenCalledWith(command);
    expect(useAuthStore.getState().user).toBeNull();
    expect(push).toHaveBeenCalledWith(ROUTES.LOGIN);
  });

  it("comes back to the page that asked when signing in again", async () => {
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(true));

    await act(async () => {
      await result.current.logout("/settings/api-keys?new=1");
    });

    expect(push).toHaveBeenCalledWith(
      `${ROUTES.LOGIN}?returnTo=${encodeURIComponent("/settings/api-keys?new=1")}`,
    );
  });

  it("clears the session, says so, and goes to the login page", async () => {
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(true));

    await act(async () => {
      await result.current.logout();
    });

    expect(apiClient.post).toHaveBeenCalledWith("/auth/logout", undefined, {
      signal: expect.any(AbortSignal),
    });
    expect(useAuthStore.getState().isAuthenticated).toBe(false);
    // The sign-in page is the confirmation; a toast over it said it twice.
    expect(toast.success).not.toHaveBeenCalled();
    expect(push).toHaveBeenCalledWith(ROUTES.LOGIN);
  });

  it("leaves nothing of the session behind", async () => {
    // The stores outlive a sign-out the way the cache does - they are module
    // scope, two of them `localStorage` - so the account signing in next was
    // shown the previous one's open conversation.
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(true));
    // Seeded after the mount adoption, which clears the stores itself - setting
    // it earlier would make this assertion pass without `logout` doing anything.
    client.setQueryData(["sessions", "list", 0], { items: [{ ip_address: "10.0.0.1" }] });
    useConversationStore.getState().setCurrentConversationId("c-1");
    useOrgStore.getState().setActiveOrgId("org-1");

    await act(async () => {
      await result.current.logout();
    });

    expect(client.getQueryData(["sessions", "list", 0])).toBeUndefined();
    expect(useConversationStore.getState().currentConversationId).toBeNull();
    expect(useOrgStore.getState().activeOrgId).toBeNull();
  });

  it.each([new TypeError("offline"), new DOMException("Aborted", "AbortError")])(
    "clears the same session even when the server could not be told: %s",
    async (failure) => {
      // A logout that fails on the network still has to end the session locally;
      // leaving somebody signed in on a shared machine is the worse outcome.
      vi.mocked(apiClient.post).mockRejectedValue(failure);
      const { result } = renderHook(() => useAuth(), { wrapper });
      await waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(true));

      await act(async () => {
        await result.current.logout();
      });

      expect(useAuthStore.getState().isAuthenticated).toBe(false);
      expect(push).toHaveBeenCalledWith(ROUTES.LOGIN);
    },
  );

  it("clears the cookies itself when the server does not answer before the deadline", async () => {
    // A request holding the session lock that the server never answered - a
    // stalled two-step setup - left Sign out doing nothing at all.
    vi.mocked(apiClient.post).mockRejectedValue(new SessionChangedError());
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(true));
    const expired = AbortSignal.abort(new DOMException("Timed out", "TimeoutError"));
    const timeout = vi.spyOn(AbortSignal, "timeout").mockReturnValue(expired);
    const direct = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}"));

    await act(async () => {
      await result.current.logout();
    });

    expect(timeout).toHaveBeenCalledWith(LOGOUT_DEADLINE_MS);
    expect(direct).toHaveBeenCalledWith(
      "/api/auth/logout",
      expect.objectContaining({ method: "POST" }),
    );
    expect(useAuthStore.getState().isAuthenticated).toBe(false);
    expect(push).toHaveBeenCalledWith(ROUTES.LOGIN);
    timeout.mockRestore();
    direct.mockRestore();
  });

  it("checks the session again on the next mount", async () => {
    // The once-per-session guard has to be released, or signing in as somebody
    // else renders the previous user until a reload.
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(1));

    await act(async () => {
      await result.current.logout();
    });
    renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2));
  });

  it("does not sign back in on a read that set out before the sign-out", async () => {
    let answer: (value: User) => void = () => {};
    vi.mocked(apiClient.get).mockReturnValue(new Promise<User>((resolve) => (answer = resolve)));
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(1));

    await act(async () => {
      await result.current.logout();
    });
    await act(async () => answer(user()));

    expect(useAuthStore.getState().user).toBeNull();
    expect(useAuthStore.getState().isAuthenticated).toBe(false);
  });
});

describe("refreshing the token by hand", () => {
  it("mints a token and re-reads who it belongs to", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ access_token: "fresh", message: "ok" });
    const { result } = renderHook(() => useAuth(), { wrapper });

    let refreshed: boolean | undefined;
    await act(async () => {
      refreshed = await result.current.refreshToken();
    });

    expect(refreshed).toBe(true);
    expect(apiClient.post).toHaveBeenCalledWith("/auth/refresh");
    expect(useAuthStore.getState().accessToken).toBe("fresh");
  });

  it("ends the session when the refresh itself is refused", async () => {
    // A 401 here means the refresh cookie is gone; staying on the page would
    // 401 every request behind it.
    vi.mocked(apiClient.post).mockRejectedValue(new ApiError(401, "No refresh cookie"));
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(true));

    let refreshed: boolean | undefined;
    await act(async () => {
      refreshed = await result.current.refreshToken();
    });

    expect(refreshed).toBe(false);
    expect(useAuthStore.getState().isAuthenticated).toBe(false);
    expect(push).toHaveBeenCalledWith(ROUTES.LOGIN);
  });

  it("keeps the session for a failure that is not a refusal", async () => {
    // A 502 from the proxy is not a reason to sign somebody out.
    vi.mocked(apiClient.post).mockRejectedValue(new ApiError(502, "Bad gateway"));
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(true));

    let refreshed: boolean | undefined;
    await act(async () => {
      refreshed = await result.current.refreshToken();
    });

    expect(refreshed).toBe(false);
    expect(useAuthStore.getState().isAuthenticated).toBe(true);
    expect(push).not.toHaveBeenCalledWith(ROUTES.LOGIN);
  });
});

describe("a read the identity changed underneath", () => {
  it("discards a poll read that a re-authentication overtook", async () => {
    // The shared ten-minute read is in flight when the cookies are swapped for
    // somebody else's - an impersonation starting. Landing last, it would put the
    // administrator and their token back in the store while every request runs
    // as the other account (#1044).
    vi.useFakeTimers();
    vi.mocked(apiClient.get).mockResolvedValue({ ...user(), access_token: "t-admin" });
    renderHook(() => useAuth(), { wrapper });
    await vi.waitFor(() => expect(useAuthStore.getState().accessToken).toBe("t-admin"));

    let releasePoll: (value: unknown) => void = () => {};
    vi.mocked(apiClient.get).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          releasePoll = resolve;
        }),
    );
    await act(async () => {
      vi.advanceTimersByTime(10 * 60 * 1000);
      await Promise.resolve();
    });

    vi.mocked(apiClient.get).mockResolvedValue({
      ...user({ id: "u-2", email: "customer@example.com" }),
      access_token: "t-target",
    });
    const { result } = renderHook(() => useReauthenticate(), { wrapper });
    await act(() => result.current());
    expect(useAuthStore.getState().user?.id).toBe("u-2");

    await act(async () => {
      releasePoll({ ...user(), access_token: "t-admin" });
      await Promise.resolve();
    });

    expect(useAuthStore.getState().user?.id).toBe("u-2");
    expect(useAuthStore.getState().accessToken).toBe("t-target");
  });

  it("discards a re-read that a later one overtook", async () => {
    const { result } = renderHook(() => useReauthenticate(), { wrapper });
    let releaseFirst: (value: unknown) => void = () => {};
    vi.mocked(apiClient.get).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          releaseFirst = resolve;
        }),
    );
    let first: Promise<void> = Promise.resolve();
    act(() => {
      first = result.current();
    });

    vi.mocked(apiClient.get).mockResolvedValue({ ...user({ id: "u-2" }), access_token: "t-2" });
    await act(() => result.current());
    await act(async () => {
      releaseFirst({ ...user({ id: "u-1" }), access_token: "t-1" });
      await first;
    });

    expect(useAuthStore.getState().user?.id).toBe("u-2");
    expect(useAuthStore.getState().accessToken).toBe("t-2");
  });
});

describe("keeping the in-memory token fresh", () => {
  it("re-reads the token ahead of expiry, on one shared timer", async () => {
    // Access tokens last 15 minutes and the websocket authenticates with the
    // in-memory one; without this the chat goes "Offline" in a tab left open.
    vi.useFakeTimers();
    vi.mocked(apiClient.get).mockResolvedValue({ ...user(), access_token: "t-1" });
    renderHook(() => useAuth(), { wrapper });
    renderHook(() => useAuth(), { wrapper });
    await vi.waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(true));

    vi.mocked(apiClient.get).mockResolvedValue({ ...user(), access_token: "t-2" });
    await act(async () => {
      vi.advanceTimersByTime(10 * 60 * 1000);
      await Promise.resolve();
    });

    await vi.waitFor(() => expect(useAuthStore.getState().accessToken).toBe("t-2"));
    // One interval, not one per mount: the session check on mount plus a single
    // refresh, from two mounted hooks.
    expect(vi.mocked(apiClient.get).mock.calls).toHaveLength(2);
  });

  it("does not ask on behalf of somebody who is not signed in", async () => {
    vi.useFakeTimers();
    vi.mocked(apiClient.get).mockRejectedValue(new ApiError(401, "no session"));
    renderHook(() => useAuth(), { wrapper });
    await vi.waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(false));
    vi.mocked(apiClient.get).mockClear();

    await act(async () => {
      vi.advanceTimersByTime(10 * 60 * 1000);
      await Promise.resolve();
    });

    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("ignores a refresh that fails, because the next real request handles it", async () => {
    vi.useFakeTimers();
    vi.mocked(apiClient.get).mockResolvedValue({ ...user(), access_token: "t-1" });
    renderHook(() => useAuth(), { wrapper });
    await vi.waitFor(() => expect(useAuthStore.getState().accessToken).toBe("t-1"));

    vi.mocked(apiClient.get).mockRejectedValue(new Error("offline"));
    await act(async () => {
      vi.advanceTimersByTime(10 * 60 * 1000);
      await Promise.resolve();
    });

    expect(useAuthStore.getState().accessToken).toBe("t-1");
  });

  it("keeps the token it already has when a refresh answers without one", async () => {
    vi.useFakeTimers();
    vi.mocked(apiClient.get).mockResolvedValue({ ...user(), access_token: "t-1" });
    renderHook(() => useAuth(), { wrapper });
    await vi.waitFor(() => expect(useAuthStore.getState().accessToken).toBe("t-1"));

    vi.mocked(apiClient.get).mockResolvedValue(user());
    await act(async () => {
      vi.advanceTimersByTime(10 * 60 * 1000);
      await Promise.resolve();
    });

    expect(useAuthStore.getState().accessToken).toBe("t-1");
  });

  it("stops the timer on logout", async () => {
    vi.useFakeTimers();
    vi.mocked(apiClient.get).mockResolvedValue({ ...user(), access_token: "t-1" });
    const { result } = renderHook(() => useAuth(), { wrapper });
    await vi.waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(true));

    await act(async () => {
      await result.current.logout();
    });
    vi.mocked(apiClient.get).mockClear();
    await act(async () => {
      vi.advanceTimersByTime(30 * 60 * 1000);
      await Promise.resolve();
    });

    expect(apiClient.get).not.toHaveBeenCalled();
  });
});

describe("a page that found nobody signed in", () => {
  it("asks again when it is shown, once the console has signed in (2026-11-06)", async () => {
    // Quick Ask is built beside the console and kept loaded; built before the
    // sign-in, it said "sign in" until the app restarted.
    vi.mocked(apiClient.get).mockRejectedValueOnce(new ApiError(401, "Not authenticated"));
    renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(useAuthStore.getState().isLoading).toBe(false));
    expect(useAuthStore.getState().isAuthenticated).toBe(false);

    vi.mocked(apiClient.get).mockResolvedValueOnce({ ...user(), access_token: "after" });
    act(() => document.dispatchEvent(new Event("visibilitychange")));

    await waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(true));
    expect(useAuthStore.getState().accessToken).toBe("after");
  });

  it("asks again on focus too", async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(new ApiError(401, "Not authenticated"));
    renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(useAuthStore.getState().isLoading).toBe(false));

    vi.mocked(apiClient.get).mockResolvedValueOnce(user());
    act(() => window.dispatchEvent(new Event("focus")));

    await waitFor(() => expect(useAuthStore.getState().user?.id).toBe("u-1"));
  });

  it("does not ask on every focus once somebody is signed in", async () => {
    renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(true));
    const asked = vi.mocked(apiClient.get).mock.calls.length;

    act(() => window.dispatchEvent(new Event("focus")));

    expect(vi.mocked(apiClient.get).mock.calls.length).toBe(asked);
  });
});

it("shows loading while a signed-out panel checks the session again", async () => {
  vi.mocked(apiClient.get).mockRejectedValueOnce(new ApiError(401, "Not authenticated"));
  const { result } = renderHook(() => useAuth(), { wrapper });
  await waitFor(() => expect(result.current.isLoading).toBe(false));
  let finish!: (answer: User) => void;
  vi.mocked(apiClient.get).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  act(() => window.dispatchEvent(new Event("focus")));
  expect(result.current.isLoading).toBe(true);
  await act(async () => {
    finish(user());
  });
  expect(result.current.isAuthenticated).toBe(true);
});

it("refreshes a visible signed-out panel when another window establishes a session", async () => {
  vi.mocked(apiClient.get).mockRejectedValueOnce(new ApiError(401, "Not authenticated"));
  const { result } = renderHook(() => useAuth(), { wrapper });
  await waitFor(() => expect(result.current.isLoading).toBe(false));
  vi.mocked(apiClient.get).mockResolvedValueOnce(user());
  act(() =>
    window.dispatchEvent(
      new StorageEvent("storage", {
        key: "auth-storage",
        oldValue: "signed-out",
        newValue: "signed-in",
      }),
    ),
  );
  await waitFor(() => expect(result.current.isAuthenticated).toBe(true));
});

it("ignores unrelated storage changes and shares one session read across hook consumers", async () => {
  renderHook(() => useAuth(), { wrapper });
  renderHook(() => useAuth(), { wrapper });
  await waitFor(() => expect(useAuthStore.getState().isAuthenticated).toBe(true));
  vi.mocked(apiClient.get).mockClear();
  act(() => {
    window.dispatchEvent(new StorageEvent("storage", { key: "preferences", newValue: "changed" }));
    window.dispatchEvent(
      new StorageEvent("storage", { key: "auth-storage", oldValue: "same", newValue: "same" }),
    );
  });
  expect(apiClient.get).not.toHaveBeenCalled();
  await act(async () => {
    window.dispatchEvent(
      new StorageEvent("storage", { key: "auth-storage", oldValue: "old", newValue: "new" }),
    );
  });
  expect(apiClient.get).toHaveBeenCalledTimes(1);
});

it.each([new SessionChangedError(), new TypeError("offline"), new ApiError(401, "Expired")])(
  "an older logout must not clear the newly observed account after %s",
  async (failure) => {
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(useAuthStore.getState().user?.id).toBe("u-1"));
    let refuseOldRequest: () => void = () => {
      throw new Error("logout did not start");
    };
    vi.mocked(apiClient.post).mockReturnValueOnce(
      new Promise<never>((_resolve, reject) => {
        refuseOldRequest = () => reject(failure);
      }),
    );
    let leaving = Promise.resolve();
    act(() => {
      leaving = result.current.logout();
    });
    expect(apiClient.post).toHaveBeenCalledWith("/auth/logout", undefined, {
      signal: expect.any(AbortSignal),
    });
    act(() => {
      useAuthStore.getState().setSessionOwnerId("u-2");
      useAuthStore.getState().setUser(user({ id: "u-2", email: "second@example.com" }));
    });
    await act(async () => {
      refuseOldRequest();
      await leaving;
    });
    expect(useAuthStore.getState().user?.id).toBe("u-2");
  },
);

it.each(["login", "mfa"])(
  "does not clear an in-progress %s intent when the initial session check is cancelled",
  async (method) => {
    let cancelCheck: () => void = () => {};
    const checking = new Promise<never>((_resolve, reject) => {
      cancelCheck = () => reject(new SessionChangedError());
    });
    vi.mocked(apiClient.get).mockReturnValueOnce(checking);
    useAuthStore.getState().setAccessToken("kept-token");
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/auth/me"));
    let complete: (response: { user: User; access_token: string }) => void = () => {};
    vi.mocked(apiClient.post).mockReturnValueOnce(
      new Promise<{ user: User; access_token: string }>((resolve) => {
        complete = resolve;
      }),
    );
    let entering: Promise<unknown> = Promise.resolve();
    act(() => {
      entering =
        method === "login"
          ? result.current.login({ email: "second@example.com", password: "synthetic-only" })
          : result.current.completeMfa("synthetic-challenge", "123456");
    });
    let admitted = 0;
    await act(async () => {
      admitted = useAuthStore.getState().invalidateSessionWork();
      cancelCheck();
      await checking.catch(() => undefined);
    });
    expect(useAuthStore.getState().sessionGeneration).toBe(admitted);
    expect(useAuthStore.getState().accessToken).toBe("kept-token");
    await act(async () => {
      complete({ user: user({ id: "u-2", email: "second@example.com" }), access_token: "token-B" });
      await entering;
    });
    expect(useAuthStore.getState().user?.id).toBe("u-2");
    expect(useAuthStore.getState().accessToken).toBe("token-B");
    expect(useAuthStore.getState().isLoading).toBe(false);
  },
);

it("can check again after a cancelled session read instead of retaining a settled promise", async () => {
  vi.mocked(apiClient.get)
    .mockRejectedValueOnce(new SessionChangedError())
    .mockResolvedValue(user());
  const { result } = renderHook(() => useAuth(), { wrapper });
  await act(async () => {
    await Promise.resolve();
  });
  await act(async () => {
    window.dispatchEvent(new Event("focus"));
  });
  await waitFor(() => expect(result.current.isAuthenticated).toBe(true));
  expect(apiClient.get).toHaveBeenCalledTimes(2);
});

it("passes the complete sign-in deadline signal to the API client before it waits for HTTP admission", async () => {
  const { result } = renderHook(() => useAuth(), { wrapper });
  await waitFor(() => expect(result.current.isAuthenticated).toBe(true));
  const controller = new AbortController();
  const timeout = vi.spyOn(AbortSignal, "timeout").mockReturnValue(controller.signal);
  vi.mocked(apiClient.post).mockResolvedValueOnce({
    user: user(),
    access_token: "synthetic-token",
  });
  await act(async () => {
    await result.current.login({ email: "synthetic@example.test", password: "synthetic-only" });
  });
  expect(timeout).toHaveBeenCalledWith(SIGN_IN_TIMEOUT_MS);
  expect(SIGN_IN_TIMEOUT_MS).toBe(20_000);
  expect(apiClient.post).toHaveBeenCalledWith(
    "/auth/login",
    { email: "synthetic@example.test", password: "synthetic-only" },
    { signal: controller.signal },
  );
});

it("clears A's cached data and selections when authoritative B is adopted after local isolation", () => {
  useAuthStore.getState().setSessionOwnerId("A");
  useAuthStore.getState().setUser(user({ id: "A" }));
  client.setQueryData(["agents", "private-A"], { name: "Private A" });
  useOrgStore.getState().setActiveOrgId("org-A");
  useConversationStore.getState().setCurrentConversationId("conversation-A");
  useAuthStore.getState().dropLocalSessionView();
  expect(useAuthStore.getState().sessionOwnerId).toBeNull();
  const { result } = renderHook(() => useAdoptSession(), { wrapper });
  act(() => {
    result.current(user({ id: "B", email: "B@example.test" }), "confirmed-B-token");
  });
  expect(client.getQueryData(["agents", "private-A"])).toBeUndefined();
  expect(useOrgStore.getState().activeOrgId).toBeNull();
  expect(useConversationStore.getState().currentConversationId).toBeNull();
  expect(useAuthStore.getState().sessionOwnerId).toBe("B");
  expect(useAuthStore.getState().user?.id).toBe("B");
});
