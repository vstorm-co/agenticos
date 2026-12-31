import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { waitFor } from "@testing-library/react";
import { useAuthStore } from "./auth-store";
import { MAX_LOCK_HOLD_MS } from "@/lib/auth-lock";
import { saveDropboxDraft } from "@/lib/dropbox-draft";
import {
  DROPBOX_DRAFT_REFERENCE,
  setupDropboxDraftStorage,
  storedDropboxDraft,
} from "@/test-utils/dropbox-draft";
import type { User } from "@/types";

const createMockUser = (overrides?: Partial<User>): User => ({
  id: "test-id",
  email: "test@example.com",
  is_active: true,
  created_at: new Date().toISOString(),
  ...overrides,
});

describe("Auth Store", () => {
  beforeEach(() => {
    useAuthStore.setState({
      user: null,
      isAuthenticated: false,
      isLoading: false,
    });
  });

  it("should have initial state", () => {
    const state = useAuthStore.getState();
    expect(state.user).toBeNull();
    expect(state.isAuthenticated).toBe(false);
    expect(state.isLoading).toBe(false);
  });

  it("should set user on setUser", () => {
    const testUser = createMockUser();

    useAuthStore.getState().setUser(testUser);

    const state = useAuthStore.getState();
    expect(state.user).toEqual(testUser);
    expect(state.isAuthenticated).toBe(true);
  });

  it("should clear user on logout", () => {
    useAuthStore.getState().setUser(createMockUser());

    useAuthStore.getState().logout();

    const state = useAuthStore.getState();
    expect(state.user).toBeNull();
    expect(state.isAuthenticated).toBe(false);
  });

  it("should set loading state", () => {
    useAuthStore.getState().setLoading(true);
    expect(useAuthStore.getState().isLoading).toBe(true);

    useAuthStore.getState().setLoading(false);
    expect(useAuthStore.getState().isLoading).toBe(false);
  });
});

/**
 * Reading the session back from the server.
 *
 * The store is persisted, so a reload starts with whatever was there last time.
 * `checkAuth` is what reconciles that guess with the truth, and all three
 * outcomes have to land somewhere: signed in, signed out, and unreachable. The
 * third one is the interesting one - a network failure has to clear the session
 * rather than leave a persisted user on screen with every request behind it 401ing.
 */
describe("checkAuth", () => {
  beforeEach(() => {
    useAuthStore.setState({ user: null, isAuthenticated: false, isLoading: false });
  });

  afterEach(() => vi.unstubAllGlobals());

  it("adopts the user the server says is signed in", async () => {
    const user = createMockUser({ email: "kacper@example.com" });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: true, json: () => Promise.resolve(user) }),
    );

    await useAuthStore.getState().checkAuth();

    expect(useAuthStore.getState()).toMatchObject({
      user,
      isAuthenticated: true,
      isLoading: false,
    });
  });

  it("clears a persisted session the server no longer honours", async () => {
    // Which is what an expired refresh cookie looks like on a reload.
    useAuthStore.setState({ user: createMockUser(), isAuthenticated: true });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 401 }));

    await useAuthStore.getState().checkAuth();

    expect(useAuthStore.getState()).toMatchObject({
      user: null,
      isAuthenticated: false,
      isLoading: false,
    });
  });

  it("ends the loading state after aborting an unanswered session check", async () => {
    vi.useFakeTimers();
    try {
      const fetchMe = vi.fn(
        (_url: string, { signal }: RequestInit) =>
          new Promise<Response>((_resolve, reject) => {
            signal?.addEventListener("abort", () => reject(signal.reason));
          }),
      );
      vi.stubGlobal("fetch", fetchMe);

      const check = useAuthStore.getState().checkAuth();
      await vi.advanceTimersByTimeAsync(MAX_LOCK_HOLD_MS - 1);
      expect(useAuthStore.getState().isLoading).toBe(true);
      await vi.advanceTimersByTimeAsync(1);
      await check;

      expect(fetchMe.mock.calls[0]?.[1].signal?.reason).toMatchObject({ name: "TimeoutError" });
      expect(useAuthStore.getState().isLoading).toBe(false);
    } finally {
      vi.useRealTimers();
    }
  });

  it("clears the session when the check could not be made at all", async () => {
    // Not left loading: a spinner that never resolves is worse than a login form.
    useAuthStore.setState({ user: createMockUser(), isAuthenticated: true });
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));

    await useAuthStore.getState().checkAuth();

    expect(useAuthStore.getState()).toMatchObject({
      user: null,
      isAuthenticated: false,
      isLoading: false,
    });
  });
});

describe("the rest of the session state", () => {
  setupDropboxDraftStorage();

  it("forgets a Dropbox draft kept in the tab on logout", async () => {
    await saveDropboxDraft(
      { name: "Team", description: null, visibility: "org", app_key: "example" },
      { userId: "user-1", orgId: "org-1" },
    );
    const reference = window.sessionStorage.getItem(DROPBOX_DRAFT_REFERENCE) ?? "";
    expect(await storedDropboxDraft(reference)).toBeDefined();

    useAuthStore.getState().logout();

    expect(window.sessionStorage.getItem(DROPBOX_DRAFT_REFERENCE)).toBeNull();
    await waitFor(async () => expect(await storedDropboxDraft(reference)).toBeUndefined());
  });

  it("keeps the access token in memory and drops it on logout", () => {
    // Never persisted: it is what the websocket authenticates with, and a token
    // in local storage outlives the tab it was minted for.
    useAuthStore.getState().setAccessToken("t-1");
    expect(useAuthStore.getState().accessToken).toBe("t-1");

    useAuthStore.getState().logout();
    expect(useAuthStore.getState().accessToken).toBeNull();
  });

  it("bumps the avatar version, which is what defeats the image cache", () => {
    // The URL does not change when somebody replaces their picture, so without
    // this the old one keeps rendering until a hard reload.
    const before = useAuthStore.getState().avatarVersion;

    useAuthStore.getState().bumpAvatarVersion();

    expect(useAuthStore.getState().avatarVersion).toBe(before + 1);
  });

  it("persists who is signed in but never the token", () => {
    // The whole reason `partialize` exists here.
    const persisted = useAuthStore.persist.getOptions().partialize?.({
      ...useAuthStore.getState(),
      accessToken: "t-1",
    }) as Record<string, unknown>;

    expect(persisted).toHaveProperty("isAuthenticated");
    expect(persisted).not.toHaveProperty("accessToken");
    expect(persisted).not.toHaveProperty("sessionGeneration");
    // And the owner id, which has to survive a reload or the mount-time
    // adoption reads the same account as a new one and empties the persisted
    // organization and agent selection on every refresh.
    expect(persisted).toHaveProperty("sessionOwnerId");
    // Not the revoked-impersonation report: it is about this tab's cookies, now.
    expect(persisted).not.toHaveProperty("impersonationRevoked");
  });

  it("holds a revoked-impersonation report until the exit is taken, and drops it on logout", () => {
    useAuthStore.getState().setImpersonationRevoked(true);
    expect(useAuthStore.getState().impersonationRevoked).toBe(true);

    useAuthStore.getState().logout();
    expect(useAuthStore.getState().impersonationRevoked).toBe(false);
  });

  it("stops loading as soon as it knows there is nobody signed in", () => {
    useAuthStore.setState({ isLoading: true });

    useAuthStore.getState().setUser(null);

    expect(useAuthStore.getState()).toMatchObject({ isAuthenticated: false, isLoading: false });
  });
});

describe("mailbox proof belongs to the session and current address", () => {
  it("keeps session proof through a profile update that contains no session fields", () => {
    useAuthStore.getState().setUser(createMockUser({ email_verified: true }));
    useAuthStore.getState().setUser(createMockUser({ full_name: "Changed name" }));
    expect(useAuthStore.getState().user?.email_verified).toBe(true);
  });
  it("clears proof on a changed email or an explicit password-session response", () => {
    useAuthStore.getState().setUser(createMockUser({ email_verified: true }));
    useAuthStore.getState().setUser(createMockUser({ email: "different@example.com" }));
    expect(useAuthStore.getState().user?.email_verified).toBe(false);
    useAuthStore.getState().setUser(createMockUser({ email_verified: true }));
    useAuthStore.getState().setUser(createMockUser({ email_verified: false }));
    expect(useAuthStore.getState().user?.email_verified).toBe(false);
  });
});

it.each([200, 401])(
  "does not apply an old checkAuth %s after another account signs in",
  async (status) => {
    useAuthStore.getState().setSessionOwnerId("A");
    useAuthStore.getState().setUser(createMockUser({ id: "A" }));
    let release = (_response: Response) => {};
    const response = new Promise<Response>((resolve) => {
      release = resolve;
    });
    vi.stubGlobal("fetch", vi.fn().mockReturnValue(response));
    try {
      const check = useAuthStore.getState().checkAuth();
      await vi.waitFor(() => expect(fetch).toHaveBeenCalledOnce());
      useAuthStore.getState().logout();
      useAuthStore.getState().setSessionOwnerId("B");
      useAuthStore.getState().setUser(createMockUser({ id: "B" }));
      release(new Response(JSON.stringify(createMockUser({ id: "A" })), { status }));
      await check;
      expect(useAuthStore.getState().user?.id).toBe("B");
      expect(useAuthStore.getState().isAuthenticated).toBe(true);
    } finally {
      vi.unstubAllGlobals();
    }
  },
);

it("ignores a stale checkAuth body even when headers arrived before sign-out", async () => {
  let release = (_body: unknown) => {};
  const body = new Promise<unknown>((resolve) => {
    release = resolve;
  });
  const response = new Response("{}");
  const json = vi.spyOn(response, "json").mockReturnValue(body);
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response));
  try {
    const check = useAuthStore.getState().checkAuth();
    await vi.waitFor(() => expect(json).toHaveBeenCalledOnce());
    useAuthStore.getState().logout();
    useAuthStore.getState().setUser(createMockUser({ id: "B" }));
    release(createMockUser({ id: "A" }));
    await check;
    expect(useAuthStore.getState().user?.id).toBe("B");
  } finally {
    vi.unstubAllGlobals();
  }
});

it("drops only the local view without clearing another session's native credentials", async () => {
  const cleanup = await import("@/lib/desktop/account-cleanup");
  const clear = vi.spyOn(cleanup, "clearNativeAccount").mockResolvedValue(undefined);
  try {
    useAuthStore.getState().setSessionOwnerId("A");
    useAuthStore.getState().setUser(createMockUser({ id: "A" }));
    useAuthStore.getState().setAccessToken("local-A-token");
    const generation = useAuthStore.getState().sessionGeneration;
    useAuthStore.getState().dropLocalSessionView();
    expect(useAuthStore.getState()).toMatchObject({
      user: null,
      isAuthenticated: false,
      accessToken: null,
      sessionOwnerId: null,
    });
    expect(useAuthStore.getState().sessionGeneration).toBe(generation + 1);
    expect(clear).not.toHaveBeenCalled();
  } finally {
    clear.mockRestore();
  }
});

it("does not clear B when A's already-sent checkAuth later fails on the transport", async () => {
  useAuthStore.getState().setSessionOwnerId("A");
  useAuthStore.getState().setUser(createMockUser({ id: "A" }));
  let reject: (error: unknown) => void = () => {};
  vi.stubGlobal(
    "fetch",
    vi.fn().mockReturnValue(
      new Promise<Response>((_resolve, refuse) => {
        reject = refuse;
      }),
    ),
  );
  try {
    const check = useAuthStore.getState().checkAuth();
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledOnce());
    useAuthStore.getState().logout();
    useAuthStore.getState().setSessionOwnerId("B");
    useAuthStore.getState().setUser(createMockUser({ id: "B" }));
    reject(new TypeError("Connection closed"));
    await check;
    expect(useAuthStore.getState().user?.id).toBe("B");
    expect(useAuthStore.getState().isAuthenticated).toBe(true);
  } finally {
    vi.unstubAllGlobals();
  }
});

it("does not start an old checkAuth after it waited behind a cookie writer", async () => {
  useAuthStore.getState().setSessionOwnerId("A");
  useAuthStore.getState().setUser(createMockUser({ id: "A" }));
  let release = () => {};
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  const lock = vi.fn(async (_name: string, run: () => Promise<unknown>) => {
    await gate;
    return run();
  });
  const fetchMock = vi.fn().mockResolvedValue(new Response("{}"));
  vi.stubGlobal("navigator", { locks: { request: lock } });
  vi.stubGlobal("fetch", fetchMock);
  const check = useAuthStore.getState().checkAuth();
  try {
    await vi.waitFor(() => expect(lock).toHaveBeenCalledOnce());
    useAuthStore.getState().logout();
    useAuthStore.getState().setSessionOwnerId("B");
    useAuthStore.getState().setUser(createMockUser({ id: "B" }));
    release();
    await check;
    expect(fetchMock).not.toHaveBeenCalled();
    expect(useAuthStore.getState().user?.id).toBe("B");
  } finally {
    release();
    await check;
    vi.unstubAllGlobals();
  }
});

it("makes an ordinary already-anonymous refusal idempotent without native cleanup", async () => {
  useAuthStore.getState().logout();
  const cleanup = await import("@/lib/desktop/account-cleanup");
  const clear = vi.spyOn(cleanup, "clearNativeAccount").mockResolvedValue(undefined);
  try {
    const generation = useAuthStore.getState().sessionGeneration;
    useAuthStore.getState().setUser(null);
    useAuthStore.getState().setAccessToken(null);
    expect(useAuthStore.getState().sessionGeneration).toBe(generation);
    expect(clear).not.toHaveBeenCalled();
  } finally {
    clear.mockRestore();
  }
});

it.each(["user", "owner", "token", "authenticated-flag"])(
  "still invalidates a negative user check with observed %s",
  (kind) => {
    useAuthStore.getState().logout();
    const state = useAuthStore.getState();
    if (kind === "user") state.setUser(createMockUser({ id: "A" }));
    else if (kind === "owner") state.setSessionOwnerId("A");
    else if (kind === "token") state.setAccessToken("known-token");
    else useAuthStore.setState({ isAuthenticated: true });
    const generation = useAuthStore.getState().sessionGeneration;
    state.setUser(null);
    expect(useAuthStore.getState().sessionGeneration).toBe(generation + 1);
    expect(useAuthStore.getState().isAuthenticated).toBe(false);
  },
);

it("always invalidates an explicit sign-out even when already anonymous", () => {
  useAuthStore.getState().logout();
  const generation = useAuthStore.getState().sessionGeneration;
  useAuthStore.getState().logout();
  expect(useAuthStore.getState().sessionGeneration).toBe(generation + 1);
});

describe("keeping the session for the next page", () => {
  const kept = () => localStorage.getItem("auth-storage");

  beforeEach(() => {
    useAuthStore.getState().logout();
    useAuthStore.getState().setUser(createMockUser({ id: "mine" }));
  });

  it("leaves what another tab kept since, until its own session changes", () => {
    localStorage.setItem("auth-storage", "another tab's");
    useAuthStore.getState().setLoading(true);
    expect(kept()).toBe("another tab's");

    useAuthStore.getState().setUser(null);
    expect(kept()).toContain('"user":null');
  });

  it("does the same for a session it has only read", async () => {
    const mine = kept()!;
    useAuthStore.getState().setUser(null);
    localStorage.setItem("auth-storage", mine);
    await useAuthStore.persist.rehydrate();
    expect(useAuthStore.getState().user?.id).toBe("mine");

    localStorage.setItem("auth-storage", "another tab's");
    useAuthStore.getState().setLoading(true);
    expect(kept()).toBe("another tab's");
  });

  it("keeps the session again after what was kept is cleared", () => {
    useAuthStore.persist.clearStorage();
    expect(kept()).toBeNull();

    useAuthStore.getState().setLoading(true);
    expect(kept()).toContain('"id":"mine"');
  });
});
