/** @vitest-environment node */
import { NextRequest } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BackendApiError, backendFetch } from "@/lib/server-api";
import { ACCESS_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE } from "@/lib/session-cookie";

import { BACKEND_LOGOUT_DEADLINE_MS, POST } from "./route";

vi.mock("@/lib/server-api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/server-api")>("@/lib/server-api");
  return { ...actual, backendFetch: vi.fn() };
});

function request() {
  return new NextRequest("http://localhost:3000/api/auth/logout", {
    method: "POST",
    headers: { cookie: `${ACCESS_TOKEN_COOKIE}=acc; ${REFRESH_TOKEN_COOKIE}=ref` },
  });
}

function expiredCookies(response: Response) {
  return response.headers
    .getSetCookie()
    .filter((cookie) => /Max-Age=0/i.test(cookie))
    .map((cookie) => cookie.split("=")[0]);
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

describe("POST /api/auth/logout", () => {
  it("revokes the refresh token and expires both cookies", async () => {
    vi.mocked(backendFetch).mockResolvedValueOnce(undefined);

    const response = await POST(request());

    expect(response.status).toBe(200);
    const [path, init] = vi.mocked(backendFetch).mock.calls[0]!;
    expect(path).toBe("/api/v1/auth/logout");
    expect(init?.body).toBe(JSON.stringify({ refresh_token: "ref" }));
    expect(expiredCookies(response)).toEqual([ACCESS_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE]);
  });

  it("expires the cookies at the deadline but lets the revocation finish", async () => {
    vi.useFakeTimers();
    try {
      let answer: (value: undefined) => void = () => undefined;
      vi.mocked(backendFetch).mockImplementationOnce(
        () => new Promise((resolve) => (answer = resolve)),
      );

      const pending = POST(request());
      await vi.advanceTimersByTimeAsync(BACKEND_LOGOUT_DEADLINE_MS);
      const response = await pending;

      expect(response.status).toBe(200);
      expect(expiredCookies(response)).toEqual([ACCESS_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE]);
      // Nothing aborts the request: the backend still revokes the token.
      const [, init] = vi.mocked(backendFetch).mock.calls[0]!;
      expect(init?.signal).toBeUndefined();
      answer(undefined);
    } finally {
      vi.useRealTimers();
    }
  });

  it("logs a revocation that fails after the deadline", async () => {
    vi.useFakeTimers();
    try {
      let fail: (error: Error) => void = () => undefined;
      vi.mocked(backendFetch).mockImplementationOnce(
        () => new Promise((_resolve, reject) => (fail = reject)),
      );
      const log = vi.spyOn(console, "error").mockImplementation(() => undefined);

      const pending = POST(request());
      await vi.advanceTimersByTimeAsync(BACKEND_LOGOUT_DEADLINE_MS);
      await pending;
      fail(new Error("connection reset"));
      await vi.runAllTimersAsync();

      expect(log).toHaveBeenCalledWith("Logout backend call failed:", expect.any(Error));
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps the cookies when the backend rate-limits the revocation", async () => {
    vi.mocked(backendFetch).mockRejectedValueOnce(
      new BackendApiError(429, "Too Many Requests", { detail: "slow down" }),
    );

    const response = await POST(request());

    expect(response.status).toBe(429);
    expect(expiredCookies(response)).toEqual([]);
  });
});
