/**
 * @vitest-environment node
 *
 * The routes around confirming it is the person: typing the password again,
 * cancelling an email change from the old address, and the profile write whose
 * refusal has to reach the console as the code that asks for that confirmation.
 */
import { NextRequest } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { POST as cancelEmailChange } from "./email-change/cancel/route";
import { POST as stepUp } from "./step-up/route";
import { PATCH as patchMe } from "../users/me/route";
import { GET as listCredentials } from "../users/me/credentials/route";
import { POST as revokeCredentials } from "../users/me/credentials/revoke/route";
import { POST as dismissCredentialReview } from "../users/me/credentials/review/dismiss/route";
import { BackendApiError, backendFetch } from "@/lib/server-api";

vi.mock("@/lib/server-api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/server-api")>("@/lib/server-api");
  return { ...actual, backendFetch: vi.fn() };
});

function request(cookies: Record<string, string>, body: unknown, method = "POST"): NextRequest {
  const header = Object.entries(cookies)
    .map(([name, value]) => `${name}=${value}`)
    .join("; ");
  return new NextRequest("http://localhost:3000/api/auth", {
    method,
    headers: {
      ...(header ? { cookie: header } : {}),
      "x-forwarded-for": "203.0.113.9",
    },
    body: JSON.stringify(body),
  });
}

const STEP_UP_REFUSAL = {
  error: { code: "STEP_UP_REQUIRED", message: "Confirm it's you", details: { method: "password" } },
};

function rateLimited() {
  return new BackendApiError(429, "Too Many Requests", null, new Headers({ "retry-after": "60" }));
}

beforeEach(() => vi.clearAllMocks());

describe("typing the password again", () => {
  it("forwards it as the signed-in person, from their address", async () => {
    vi.mocked(backendFetch).mockResolvedValueOnce(null);

    const response = await stepUp(request({ agenticos_access_token: "at" }, { password: "pw" }));

    expect(response.status).toBe(200);
    expect(backendFetch).toHaveBeenCalledWith("/api/v1/auth/step-up", {
      method: "POST",
      headers: { Authorization: "Bearer at", "x-forwarded-for": "203.0.113.9" },
      body: JSON.stringify({ password: "pw" }),
    });
  });

  it("refuses without a session, before asking the backend", async () => {
    const response = await stepUp(request({}, { password: "pw" }));

    expect(response.status).toBe(401);
    expect(backendFetch).not.toHaveBeenCalled();
  });

  it("passes the backend's own refusal through, so a wrong password names its field", async () => {
    const body = { error: { code: "BAD_REQUEST", message: "x", details: { fields: [] } } };
    vi.mocked(backendFetch).mockRejectedValueOnce(new BackendApiError(400, "Bad", body));

    const response = await stepUp(request({ agenticos_access_token: "at" }, { password: "pw" }));

    expect(response.status).toBe(400);
    expect(await response.json()).toEqual(body);
  });

  it("carries a rate limit through", async () => {
    vi.mocked(backendFetch).mockRejectedValueOnce(rateLimited());

    const response = await stepUp(request({ agenticos_access_token: "at" }, { password: "pw" }));

    expect(response.status).toBe(429);
  });

  it("answers a failure of its own as one", async () => {
    vi.mocked(backendFetch).mockRejectedValueOnce(new Error("socket hang up"));

    const response = await stepUp(request({ agenticos_access_token: "at" }, { password: "pw" }));

    expect(response.status).toBe(500);
  });
});

describe("cancelling an email change from the old address", () => {
  it("needs no session, the token being the proof", async () => {
    vi.mocked(backendFetch).mockResolvedValueOnce({ success: true });

    const response = await cancelEmailChange(request({}, { token: "a-cancel-token" }));

    expect(response.status).toBe(200);
    expect(backendFetch).toHaveBeenCalledWith("/api/v1/auth/email-change/cancel", {
      method: "POST",
      headers: { "x-forwarded-for": "203.0.113.9" },
      body: JSON.stringify({ token: "a-cancel-token" }),
    });
  });

  it("says why a link was refused", async () => {
    vi.mocked(backendFetch).mockRejectedValueOnce(
      new BackendApiError(401, "This link is invalid or has expired", null),
    );

    const response = await cancelEmailChange(request({}, { token: "used" }));

    expect(response.status).toBe(401);
    expect((await response.json()).detail).toContain("This link is invalid or has expired");
  });

  it("carries a rate limit through, and answers its own failure", async () => {
    vi.mocked(backendFetch).mockRejectedValueOnce(rateLimited());
    expect((await cancelEmailChange(request({}, { token: "t" }))).status).toBe(429);

    vi.mocked(backendFetch).mockRejectedValueOnce(new Error("down"));
    expect((await cancelEmailChange(request({}, { token: "t" }))).status).toBe(500);
  });
});

describe("a profile write the backend asks to confirm first", () => {
  it("keeps the backend's code, so the console can ask", async () => {
    vi.mocked(backendFetch).mockRejectedValueOnce(
      new BackendApiError(403, "Forbidden", STEP_UP_REFUSAL),
    );

    const response = await patchMe(
      request({ agenticos_access_token: "at" }, { email: "new@example.com" }, "PATCH"),
    );

    expect(response.status).toBe(403);
    expect(await response.json()).toEqual(STEP_UP_REFUSAL);
  });

  it("says what went wrong when the backend sent no body", async () => {
    vi.mocked(backendFetch).mockRejectedValueOnce(new BackendApiError(502, "Bad Gateway", null));

    const response = await patchMe(
      request({ agenticos_access_token: "at" }, { full_name: "A" }, "PATCH"),
    );

    expect(response.status).toBe(502);
    expect((await response.json()).detail).toContain("Bad Gateway");
  });
});

describe("what acts as the person", () => {
  it("is read, revoked and kept through the console's own proxy, signed in", async () => {
    expect((await listCredentials(request({}, undefined, "GET"))).status).toBe(401);
    expect((await revokeCredentials(request({}, {}))).status).toBe(401);
    expect((await dismissCredentialReview(request({}, {}))).status).toBe(401);
  });
});
