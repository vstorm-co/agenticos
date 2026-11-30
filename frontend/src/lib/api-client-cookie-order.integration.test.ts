import { NextRequest, type NextResponse } from "next/server";
import { afterEach, expect, it, vi } from "vitest";
import { POST as login } from "@/app/api/auth/login/route";
import { POST as refresh } from "@/app/api/auth/refresh/route";
import { apiClient } from "./api-client";
import { SessionChangedError } from "./api-error";
import { ACCESS_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE } from "./session-cookie";
import { useAuthStore } from "@/stores";

const backend = vi.hoisted(() => vi.fn());
vi.mock("@/lib/server-api", async (original) => ({
  ...(await original<typeof import("@/lib/server-api")>()),
  backendFetch: backend,
}));
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it.each([true, false])(
  "orders real refresh/login cookie handlers and refuses A's retry before B's body is adopted (Web Locks=%s)",
  async (webLocks) => {
    const tokenA = `header.${btoa(JSON.stringify({ sid: "session-A", sub: "A" }))}.signature`;
    const tokenB = `header.${btoa(JSON.stringify({ sid: "session-B", sub: "B" }))}.signature`;
    const personB = { id: "B", email: "B@example.test", is_active: true, created_at: "" };
    useAuthStore.getState().logout();
    useAuthStore.getState().setSessionOwnerId("A");
    useAuthStore.getState().setUser({ ...personB, id: "A" });
    useAuthStore.getState().setAccessToken(tokenA);
    localStorage.clear();
    let queue = Promise.resolve();
    const request = (
      _name: string,
      option: LockOptions | (() => Promise<unknown>),
      callback?: () => Promise<unknown>,
    ) => {
      const run = typeof option === "function" ? option : callback;
      if (!run) throw new Error("Missing lock callback");
      const result = queue.then(run);
      queue = result.then(
        () => undefined,
        () => undefined,
      );
      return result;
    };
    vi.stubGlobal("navigator", webLocks ? { locks: { request } } : {});
    let releaseRefresh = () => {};
    const refreshGate = new Promise<void>((resolve) => {
      releaseRefresh = resolve;
    });
    let releaseLoginBody = () => {};
    const loginBodyGate = new Promise<void>((resolve) => {
      releaseLoginBody = resolve;
    });
    const events: string[] = [];
    const jar = new Map([
      [ACCESS_TOKEN_COOKIE, tokenA],
      [REFRESH_TOKEN_COOKIE, "refresh-A"],
    ]);
    function install(response: NextResponse) {
      for (const name of [ACCESS_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE]) {
        const cookie = response.cookies.get(name);
        if (cookie) jar.set(name, cookie.value);
      }
    }
    backend.mockImplementation(async (path: string) => {
      if (path === "/api/v1/auth/refresh") {
        events.push("refresh-started");
        await refreshGate;
        return { access_token: tokenA, refresh_token: "renewed-A" };
      }
      if (path === "/api/v1/auth/login")
        return { access_token: tokenB, refresh_token: "refresh-B" };
      if (path === "/api/v1/auth/me") return personB;
      throw new Error(`Unexpected backend path: ${path}`);
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, options: RequestInit = {}) => {
        const headers = new Headers(options.headers);
        headers.set("cookie", [...jar].map(([name, value]) => `${name}=${value}`).join("; "));
        const { signal, ...requestOptions } = options;
        const req = new NextRequest(`http://console.test${url}`, {
          ...requestOptions,
          headers,
          ...(signal ? { signal } : {}),
        });
        if (url === "/api/agents/synthetic/sharing/grants") {
          events.push(jar.get(ACCESS_TOKEN_COOKIE) === tokenA ? "write-as-A" : "write-as-B");
          return new Response("{}", { status: 401 });
        }
        if (url === "/api/auth/refresh") {
          const response = await refresh(req);
          install(response);
          events.push("refresh-cookies-A");
          return response;
        }
        if (url.startsWith("/api/auth/login")) {
          const response = await login(req);
          const body = await response.text();
          install(response);
          events.push("login-cookies-B");
          vi.spyOn(response, "text").mockImplementation(async () => {
            await loginBodyGate;
            return body;
          });
          return response;
        }
        throw new Error(`Unexpected browser path: ${url}`);
      }),
    );
    const write = apiClient
      .post("/agents/synthetic/sharing/grants", { level: "edit" })
      .catch((error: unknown) => error);
    let signingIn: Promise<unknown> | undefined;
    try {
      await vi.waitFor(() => expect(events).toContain("refresh-started"));
      signingIn = apiClient.post("/auth/login?fixture=ordering", {
        email: personB.email,
        password: "synthetic-only",
      });
      expect(events).not.toContain("login-cookies-B");
      releaseRefresh();
      await vi.waitFor(() => expect(events).toContain("login-cookies-B"));
      expect(jar.get(ACCESS_TOKEN_COOKIE)).toBe(tokenB);
      expect(useAuthStore.getState().user?.id).toBe("A");
      expect(await write).toBeInstanceOf(SessionChangedError);
      expect(events).toEqual([
        "write-as-A",
        "refresh-started",
        "refresh-cookies-A",
        "login-cookies-B",
      ]);
      releaseLoginBody();
      await expect(signingIn).resolves.toMatchObject({ user: personB });
    } finally {
      releaseRefresh();
      releaseLoginBody();
      await Promise.allSettled([write, signingIn]);
    }
  },
);
