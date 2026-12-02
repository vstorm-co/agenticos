import { afterEach, beforeEach, expect, it, vi } from "vitest";
import * as authLock from "./auth-lock";
import { ApiError, SessionChangedError } from "./api-error";
import { apiClient } from "./api-client";
import { useAuthStore, useOrgStore } from "@/stores";

function deferred() {
  let release!: (response: Response) => void;
  const promise = new Promise<Response>((resolve) => {
    release = resolve;
  });
  return { promise, release };
}
function signedIn(id: string) {
  const store = useAuthStore.getState();
  store.setSessionOwnerId(id);
  store.setUser({ id, email: `${id}@example.test`, is_active: true, created_at: "" });
  store.setAccessToken(`token-${id}`);
  useOrgStore.setState({ activeOrgId: "same-org" });
}
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

const ok = () => new Response(JSON.stringify({ access_token: "refreshed-token" }), { status: 200 });
const unauthorized = () => new Response(JSON.stringify({ detail: "Expired" }), { status: 401 });
beforeEach(() => {
  localStorage.clear();
  useAuthStore.getState().logout();
  signedIn("A");
});

it.each(["B", "A"])(
  "does not replay A's pending write after logout and login as %s",
  async (next) => {
    const first = deferred();
    const fetchMock = vi
      .fn()
      .mockReturnValueOnce(first.promise)
      .mockImplementation(async () => ok());
    vi.stubGlobal("fetch", fetchMock);
    const result = apiClient.post("/agents/synthetic/sharing/grants", { level: "edit" }).then(
      () => "resolved",
      () => "refused",
    );
    useAuthStore.getState().logout();
    signedIn(next);
    first.release(unauthorized());
    const outcome = await result;
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      "/api/agents/synthetic/sharing/grants",
    ]);
    expect(outcome).toBe("refused");
    expect(useAuthStore.getState().accessToken).toBe(`token-${next}`);
  },
);

it.each([200, 401])(
  "does not mutate B's session after A's in-flight refresh returns %s",
  async (status) => {
    const refresh = deferred();
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(unauthorized())
      .mockReturnValueOnce(refresh.promise)
      .mockImplementation(async () => ok());
    vi.stubGlobal("fetch", fetchMock);
    const result = apiClient.post("/agents/synthetic/sharing/grants", { level: "edit" }).then(
      () => "resolved",
      () => "refused",
    );
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    useAuthStore.getState().logout();
    signedIn("B");
    refresh.release(status === 200 ? ok() : unauthorized());
    await result;
    expect(useAuthStore.getState().user?.id).toBe("B");
    expect(useAuthStore.getState().isAuthenticated).toBe(true);
    expect(useAuthStore.getState().accessToken).toBe("token-B");
    expect(fetchMock).toHaveBeenCalledTimes(2);
  },
);

it("retains ordinary refresh for the same owner after a profile update", async () => {
  const first = deferred();
  const fetchMock = vi
    .fn()
    .mockReturnValueOnce(first.promise)
    .mockImplementation(async () => ok());
  vi.stubGlobal("fetch", fetchMock);
  const result = apiClient.post("/agents/synthetic", { name: "updated" });
  useAuthStore.getState().setUser({
    id: "A",
    email: "A@example.test",
    full_name: "Updated profile",
    is_active: true,
    created_at: "",
  });
  useAuthStore.getState().setSessionOwnerId("A");
  first.release(unauthorized());
  await expect(result).resolves.toEqual({ access_token: "refreshed-token" });
  expect(fetchMock).toHaveBeenCalledTimes(3);
});

it("can recover the initial auth/me request before an owner or user is loaded", async () => {
  useAuthStore.getState().logout();
  const fetchMock = vi
    .fn()
    .mockResolvedValueOnce(unauthorized())
    .mockResolvedValueOnce(ok())
    .mockResolvedValueOnce(new Response(JSON.stringify({ id: "A" }), { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
  await expect(apiClient.get("/auth/me")).resolves.toEqual({ id: "A" });
  expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
    "/api/auth/me",
    "/api/auth/refresh",
    "/api/auth/me",
  ]);
  expect(useAuthStore.getState().accessToken).toBe("refreshed-token");
});

it("keeps B's refresh flight after A settles, and deduplicates B's concurrent retries", async () => {
  const lock = vi.spyOn(authLock, "withAuthLock");
  const refreshA = deferred();
  const refreshB = deferred();
  let refreshes = 0;
  const visits = new Map<string, number>();
  const fetchMock = vi.fn((url: string) => {
    if (url === "/api/auth/refresh") return ++refreshes === 1 ? refreshA.promise : refreshB.promise;
    const count = (visits.get(url) ?? 0) + 1;
    visits.set(url, count);
    return Promise.resolve(count === 1 ? unauthorized() : ok());
  });
  vi.stubGlobal("fetch", fetchMock);
  const a = apiClient.post("/agents/A", {}).catch(() => "refused");
  await vi.waitFor(() => expect(refreshes).toBe(1));
  useAuthStore.getState().logout();
  signedIn("B");
  const b1 = apiClient.post("/agents/B1", {});
  await vi.waitFor(() => expect(lock).toHaveBeenCalledTimes(2));
  refreshA.release(ok());
  expect(await a).toBe("refused");
  await vi.waitFor(() => expect(refreshes).toBe(2));
  expect(useAuthStore.getState().accessToken).toBe("token-B");
  const b2 = apiClient.post("/agents/B2", {});
  await vi.waitFor(() => expect(visits.get("/api/agents/B2")).toBe(1));
  expect(refreshes).toBe(2);
  refreshB.release(ok());
  await expect(b1).resolves.toEqual({ access_token: "refreshed-token" });
  await expect(b2).resolves.toEqual({ access_token: "refreshed-token" });
  expect(refreshes).toBe(2);
  expect(useAuthStore.getState().user?.id).toBe("B");
});

function jwt(sid: string, sub = "A", nonce = "first") {
  return `header.${btoa(JSON.stringify({ sid, sub, nonce }))}.signature`;
}

it("does not replay a pending write after the same account receives a new session", async () => {
  useAuthStore.getState().setAccessToken(jwt("old-session"));
  const first = deferred();
  const fetchMock = vi
    .fn()
    .mockReturnValueOnce(first.promise)
    .mockImplementation(async () => ok());
  vi.stubGlobal("fetch", fetchMock);
  const result = apiClient.post("/agents/synthetic", {}).catch((error: unknown) => error);
  useAuthStore.getState().setAccessToken(jwt("new-session"));
  first.release(unauthorized());
  expect(await result).toMatchObject({ name: "AbortError" });
  expect(fetchMock).toHaveBeenCalledTimes(1);
});

it("refreshes a token with the same SID without cancelling its retry", async () => {
  useAuthStore.getState().setAccessToken(jwt("same-session"));
  const renewed = jwt("same-session", "A", "renewed");
  const fetchMock = vi
    .fn()
    .mockResolvedValueOnce(unauthorized())
    .mockResolvedValueOnce(new Response(JSON.stringify({ access_token: renewed })))
    .mockResolvedValueOnce(new Response(JSON.stringify({ saved: true })));
  vi.stubGlobal("fetch", fetchMock);
  await expect(apiClient.post("/agents/synthetic", {})).resolves.toEqual({ saved: true });
  expect(useAuthStore.getState().accessToken).toBe(renewed);
  expect(fetchMock).toHaveBeenCalledTimes(3);
});

it.each([
  ["different-session", "A"],
  ["same-session", "B"],
])("rejects refresh proof for SID %s and subject %s before installing it", async (sid, sub) => {
  const original = jwt("same-session");
  useAuthStore.getState().setAccessToken(original);
  const fetchMock = vi
    .fn()
    .mockResolvedValueOnce(unauthorized())
    .mockResolvedValueOnce(new Response(JSON.stringify({ access_token: jwt(sid, sub) })));
  vi.stubGlobal("fetch", fetchMock);
  await expect(apiClient.post("/agents/synthetic", {})).rejects.toMatchObject({
    name: "AbortError",
  });
  expect(fetchMock).toHaveBeenCalledTimes(2);
  expect(useAuthStore.getState().accessToken).toBeNull();
  expect(useAuthStore.getState().user).toBeNull();
  expect(localStorage.getItem("agenticos:auth-refreshed-at")).toBeNull();
});

it("checks the context after reading a deferred refresh body and unsubscribes", async () => {
  const body = deferred();
  const response = new Response("{}");
  const json = vi
    .spyOn(response, "json")
    .mockImplementation(async () => (await body.promise).json());
  const originalSubscribe = useAuthStore.subscribe;
  const unsubscribed = vi.fn();
  const subscription = vi.spyOn(useAuthStore, "subscribe").mockImplementation((listener) => {
    const off = originalSubscribe(listener);
    return () => {
      off();
      unsubscribed();
    };
  });
  const fetchMock = vi.fn().mockResolvedValueOnce(unauthorized()).mockResolvedValueOnce(response);
  vi.stubGlobal("fetch", fetchMock);
  try {
    const result = apiClient.post("/agents/synthetic", {}).catch(() => "refused");
    await vi.waitFor(() => expect(json).toHaveBeenCalledOnce());
    useAuthStore.getState().logout();
    signedIn("B");
    expect(fetchMock.mock.calls[1]?.[1].signal.aborted).toBe(true);
    body.release(ok());
    expect(await result).toBe("refused");
    expect(useAuthStore.getState().accessToken).toBe("token-B");
    expect(unsubscribed).toHaveBeenCalledOnce();
  } finally {
    subscription.mockRestore();
  }
});

it.each(["IMPERSONATION_ENDED", "SESSION_EXPIRED"])(
  "preserves B when A's refused refresh body resolves with %s",
  async (code) => {
    const body = deferred();
    const response = unauthorized();
    const json = vi
      .spyOn(response, "json")
      .mockImplementation(async () => (await body.promise).json());
    const fetchMock = vi.fn().mockResolvedValueOnce(unauthorized()).mockResolvedValueOnce(response);
    vi.stubGlobal("fetch", fetchMock);
    const result = apiClient.post("/agents/synthetic", {}).catch((error: unknown) => error);
    await vi.waitFor(() => expect(json).toHaveBeenCalledOnce());
    useAuthStore.getState().logout();
    signedIn("B");
    body.release(new Response(JSON.stringify({ code }), { status: 401 }));
    expect(await result).toBeInstanceOf(SessionChangedError);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(useAuthStore.getState().user?.id).toBe("B");
    expect(useAuthStore.getState().accessToken).toBe("token-B");
    expect(useAuthStore.getState().isAuthenticated).toBe(true);
    expect(useAuthStore.getState().impersonationRevoked).toBe(false);
  },
);

it.each(["/auth/me", "/auth/refresh", "/agents/synthetic"])(
  "does not spend B's cookie after %s waited for the auth lock",
  async (endpoint) => {
    let release = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const lock = vi.fn(
      async (
        _name: string,
        option: LockOptions | (() => Promise<unknown>),
        callback?: () => Promise<unknown>,
      ) => {
        const run = typeof option === "function" ? option : callback;
        if (!run) throw new Error("Missing lock callback");
        await gate;
        return run();
      },
    );
    vi.stubGlobal("navigator", { locks: { request: lock } });
    const fetchMock = vi.fn().mockResolvedValue(unauthorized());
    vi.stubGlobal("fetch", fetchMock);
    const result = (
      endpoint === "/auth/me" ? apiClient.get(endpoint) : apiClient.post(endpoint, {})
    ).catch((error: unknown) => error);
    await vi.waitFor(() => expect(lock).toHaveBeenCalledOnce());
    useAuthStore.getState().logout();
    signedIn("B");
    release();
    await result;
    expect(fetchMock).toHaveBeenCalledTimes(endpoint === "/agents/synthetic" ? 1 : 0);
    expect(useAuthStore.getState().accessToken).toBe("token-B");
  },
);

it("does not return an explicit refresh body to a different account", async () => {
  let release = (_text: string) => {};
  const text = new Promise<string>((resolve) => {
    release = resolve;
  });
  const response = new Response("{}");
  vi.spyOn(response, "text").mockReturnValue(text);
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response));
  const result = apiClient.post("/auth/refresh").catch((error: unknown) => error);
  await vi.waitFor(() => expect(response.text).toHaveBeenCalledOnce());
  useAuthStore.getState().logout();
  signedIn("B");
  release(JSON.stringify({ access_token: "late-token" }));
  expect(await result).toMatchObject({ name: "AbortError" });
  expect(useAuthStore.getState().accessToken).toBe("token-B");
});

it("does not return an old write result after its response body crosses an account switch", async () => {
  let release = (_text: string) => {};
  const text = new Promise<string>((resolve) => {
    release = resolve;
  });
  const response = new Response("{}");
  vi.spyOn(response, "text").mockReturnValue(text);
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response));
  const result = apiClient.post("/agents/synthetic", {}).catch((error: unknown) => error);
  await vi.waitFor(() => expect(response.text).toHaveBeenCalledOnce());
  useAuthStore.getState().logout();
  signedIn("B");
  release(JSON.stringify({ saved: true }));
  expect(await result).toMatchObject({ name: "AbortError" });
});

it.each([new TypeError("offline"), new DOMException("Aborted", "AbortError")])(
  "normalizes stale transport failure %s to session cancellation",
  async (failure) => {
    let reject = (_error: unknown) => {};
    const pending = new Promise<Response>((_resolve, refuse) => {
      reject = refuse;
    });
    vi.stubGlobal("fetch", vi.fn().mockReturnValue(pending));
    const result = apiClient.post("/agents/synthetic", {}).catch((error: unknown) => error);
    useAuthStore.getState().logout();
    signedIn("B");
    reject(failure);
    expect(await result).toMatchObject({ name: "AbortError", constructor: SessionChangedError });
  },
);

it.each([
  ["POST", "/auth/login"],
  ["POST", "/auth/ldap/login"],
  ["POST", "/auth/oauth-callback"],
  ["POST", "/auth/magic-link/verify"],
  ["POST", "/auth/mfa/verify"],
  ["POST", "/auth/mfa/totp/confirm"],
  ["POST", "/auth/mfa/totp/disable"],
  ["POST", "/auth/pair"],
  ["POST", "/auth/password/change"],
  ["POST", "/auth/logout"],
  ["DELETE", "/auth/impersonation"],
  ["POST", "/admin/users/synthetic/impersonate"],
])(
  "serializes %s %s and invalidates older retries before its cookie effect",
  async (method, endpoint) => {
    const renewing = deferred();
    let refreshStarted = false;
    let writerStarted = false;
    const fetchMock = vi.fn((url: string) => {
      if (url === "/api/agents/synthetic") return Promise.resolve(unauthorized());
      if (url === "/api/auth/refresh") {
        refreshStarted = true;
        return renewing.promise;
      }
      if (url === `/api${endpoint}?ordering=proof`) {
        writerStarted = true;
        return Promise.resolve(ok());
      }
      throw new Error(`Unexpected request: ${url}`);
    });
    vi.stubGlobal("navigator", {});
    vi.stubGlobal("fetch", fetchMock);
    const older = apiClient.post("/agents/synthetic", {}).catch((error: unknown) => error);
    await vi.waitFor(() => expect(refreshStarted).toBe(true));
    const writer = apiClient.raw(`${endpoint}?ordering=proof`, { method });
    try {
      expect(writerStarted).toBe(false);
      renewing.release(ok());
      await writer;
      expect(await older).toBeInstanceOf(SessionChangedError);
      expect(fetchMock.mock.calls.filter(([url]) => url === "/api/agents/synthetic")).toHaveLength(
        1,
      );
      expect(writerStarted).toBe(true);
    } finally {
      renewing.release(ok());
      await Promise.allSettled([older, writer]);
    }
  },
);

it.each([true, false])(
  "honors a sign-in deadline while queued and never sends its cancelled callback (Web Locks=%s)",
  async (webLocks) => {
    const controller = new AbortController();
    let release = () => {};
    let late: () => Promise<unknown> = async () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    let held: Promise<unknown> = Promise.resolve();
    if (webLocks) {
      vi.stubGlobal("navigator", {
        locks: {
          request: (_name: string, options: LockOptions, run: () => Promise<unknown>) => {
            expect(options.signal).toBe(controller.signal);
            late = run;
            return new Promise<never>((_resolve, reject) => {
              options.signal?.addEventListener("abort", () => reject(options.signal?.reason), {
                once: true,
              });
            });
          },
        },
      });
    } else {
      vi.stubGlobal("navigator", {});
      held = authLock.withAuthLock(async () => {
        await gate;
      });
    }
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const remove = vi.spyOn(controller.signal, "removeEventListener");
    const signingIn = apiClient.post(
      "/auth/login",
      { email: "synthetic@example.test", password: "synthetic-only" },
      { signal: controller.signal },
    );
    try {
      await Promise.resolve();
      controller.abort(new DOMException("Sign-in deadline expired", "TimeoutError"));
      await expect(signingIn).rejects.toMatchObject({ name: "TimeoutError" });
      expect(fetchMock).not.toHaveBeenCalled();
      if (webLocks) await expect(late()).rejects.toMatchObject({ name: "TimeoutError" });
      else expect(remove).toHaveBeenCalledWith("abort", expect.any(Function));
    } finally {
      release();
      await held;
    }
    if (!webLocks) await authLock.withAuthLock(async () => {});
    expect(fetchMock).not.toHaveBeenCalled();
  },
);

it.each(["internal", "manual"])(
  "isolates the still-current A view after %s refresh observes B cookies",
  async (kind) => {
    useAuthStore.getState().setAccessToken(jwt("known-A", "A"));
    vi.stubGlobal("navigator", {});
    let cookieActor = "A";
    const writes: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url === "/api/agents/first") return unauthorized();
        if (url === "/api/auth/refresh") {
          cookieActor = "B";
          return Response.json({ access_token: jwt("known-B", "B") });
        }
        if (url === "/api/agents/second") {
          writes.push(cookieActor);
          return Response.json({ saved: true });
        }
        throw new Error(`Unexpected request: ${url}`);
      }),
    );
    const request =
      kind === "internal" ? apiClient.post("/agents/first", {}) : apiClient.post("/auth/refresh");
    await expect(request).rejects.toBeInstanceOf(SessionChangedError);
    expect(cookieActor).toBe("B");
    if (useAuthStore.getState().isAuthenticated) await apiClient.post("/agents/second", {});
    expect(writes).toEqual([]);
    expect(useAuthStore.getState()).toMatchObject({
      user: null,
      isAuthenticated: false,
      accessToken: null,
      sessionOwnerId: null,
    });
  },
);

it("does not deliver A's delayed refusal details to a newer B context", async () => {
  let release: (value: unknown) => void = () => {};
  const body = new Promise<unknown>((resolve) => {
    release = resolve;
  });
  const response = new Response("{}", { status: 403 });
  const json = vi.spyOn(response, "json").mockReturnValue(body);
  const fetchMock = vi.fn().mockResolvedValue(response);
  vi.stubGlobal("fetch", fetchMock);
  const result = apiClient.post("/agents/synthetic", {}).catch((error: unknown) => error);
  await vi.waitFor(() => expect(json).toHaveBeenCalledOnce());
  useAuthStore.getState().logout();
  signedIn("B");
  release({ error: { code: "AUTHORIZATION_ERROR", message: "A-only refusal" } });
  expect(await result).toBeInstanceOf(SessionChangedError);
  expect(useAuthStore.getState().user?.id).toBe("B");
  expect(fetchMock).toHaveBeenCalledOnce();
});

it.each([false, true])(
  "preserves body transport failures only for the current context: changed=%s",
  async (changed) => {
    let reject: (error: unknown) => void = () => {};
    const body = new Promise<string>((_resolve, refuse) => {
      reject = refuse;
    });
    const response = new Response("{}");
    const text = vi.spyOn(response, "text").mockReturnValue(body);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response));
    const result = apiClient.post("/agents/synthetic", {}).catch((error: unknown) => error);
    await vi.waitFor(() => expect(text).toHaveBeenCalledOnce());
    if (changed) {
      useAuthStore.getState().logout();
      signedIn("B");
    }
    const failure = new TypeError("Connection closed during response body");
    reject(failure);
    const outcome = await result;
    if (changed) expect(outcome).toBeInstanceOf(SessionChangedError);
    else expect(outcome).toBe(failure);
    expect(useAuthStore.getState().user?.id).toBe(changed ? "B" : "A");
  },
);

it("keeps an initial anonymous refusal from cancelling a queued first sign-in", async () => {
  useAuthStore.getState().logout();
  vi.stubGlobal("navigator", {});
  const refusal = deferred();
  let refreshing = false;
  const sent: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      sent.push(url);
      if (url === "/api/auth/me") return Promise.resolve(unauthorized());
      if (url === "/api/auth/refresh") {
        refreshing = true;
        return refusal.promise;
      }
      if (url === "/api/auth/login")
        return Promise.resolve(
          Response.json({ user: { id: "B" }, access_token: jwt("B-session", "B") }),
        );
      throw new Error(`Unexpected request: ${url}`);
    }),
  );
  const checking = apiClient.get("/auth/me").catch((error: unknown) => {
    if (error instanceof ApiError && error.status === 401) {
      useAuthStore.getState().setUser(null);
      useAuthStore.getState().setAccessToken(null);
    }
    return error;
  });
  await vi.waitFor(() => expect(refreshing).toBe(true));
  const signingIn = apiClient.post("/auth/login", {
    email: "B@example.test",
    password: "synthetic-only",
  });
  refusal.release(unauthorized());
  try {
    await expect(signingIn).resolves.toMatchObject({ user: { id: "B" } });
    expect(sent.filter((url) => url === "/api/auth/login")).toHaveLength(1);
  } finally {
    refusal.release(unauthorized());
    await checking;
  }
});

it("keeps an empty anonymous retried refusal idempotent", async () => {
  useAuthStore.getState().logout();
  const generation = useAuthStore.getState().sessionGeneration;
  authLock.markRefreshed();
  const fetchMock = vi.fn().mockImplementation(async () => unauthorized());
  vi.stubGlobal("fetch", fetchMock);
  await expect(apiClient.get("/auth/me")).rejects.toMatchObject({ status: 401 });
  expect(fetchMock).toHaveBeenCalledTimes(2);
  expect(useAuthStore.getState().sessionGeneration).toBe(generation);
});

it.each(["user", "owner", "token", "authenticated-flag"])(
  "still invalidates an observed %s view on refresh refusal",
  async (kind) => {
    useAuthStore.getState().logout();
    const state = useAuthStore.getState();
    if (kind === "user")
      state.setUser({ id: "A", email: "A@example.test", is_active: true, created_at: "" });
    else if (kind === "owner") state.setSessionOwnerId("A");
    else if (kind === "token") state.setAccessToken(jwt("A-session", "A"));
    else useAuthStore.setState({ isAuthenticated: true });
    const generation = useAuthStore.getState().sessionGeneration;
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async () => unauthorized()),
    );
    await expect(apiClient.get("/agents/synthetic")).rejects.toMatchObject({ status: 401 });
    expect(useAuthStore.getState().sessionGeneration).toBe(generation + 1);
    expect(useAuthStore.getState()).toMatchObject({
      user: null,
      isAuthenticated: false,
      sessionOwnerId: null,
      accessToken: null,
    });
  },
);

it.each([
  ["POST", "/auth/login", false],
  ["POST", "/auth/logout", false],
  ["DELETE", "/auth/impersonation", false],
  ["GET", "/auth/me", true],
])("uses a request deadline for %s %s: %s", async (method, endpoint, cancelOnTimeout) => {
  const lock = vi.spyOn(authLock, "withAuthLock");
  vi.stubGlobal("navigator", {});
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(ok()));

  await apiClient.raw(endpoint, { method });

  expect(lock).toHaveBeenCalledWith(expect.any(Function), undefined, { cancelOnTimeout });
});

it.each(["/api/auth/me", "/api/auth/refresh"])(
  "aborts a hung %s before the next sign-in can write cookies",
  async (hungPath) => {
    vi.useFakeTimers();
    vi.stubGlobal("navigator", {});
    const order: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string, init?: RequestInit): Promise<Response> => {
        if (url === hungPath) {
          const signal = init?.signal;
          order.push("pending");
          return new Promise((_resolve, reject) => {
            signal?.addEventListener("abort", () => {
              order.push("aborted");
              reject(signal.reason);
            });
          });
        }
        if (url === "/api/auth/login") {
          order.push("signed in");
          return Promise.resolve(ok());
        }
        return Promise.resolve(unauthorized());
      }),
    );
    const pending = apiClient
      .get(hungPath === "/api/auth/me" ? "/auth/me" : "/agents")
      .catch(() => undefined);
    await vi.advanceTimersByTimeAsync(0);
    expect(order).toEqual(["pending"]);

    const signIn = apiClient.raw("/auth/login", { method: "POST" });
    await vi.advanceTimersByTimeAsync(authLock.MAX_LOCK_HOLD_MS - 1);
    expect(order).toEqual(["pending"]);

    await vi.advanceTimersByTimeAsync(1);
    await pending;
    await signIn;
    expect(order).toEqual(["pending", "aborted", "signed in"]);
  },
);
