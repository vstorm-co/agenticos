import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { POST as reauthorize } from "../app/api/secrets/dropbox/reauthorize/route";
import { POST as authorize } from "../app/api/secrets/dropbox/authorize/route";
import { GET as callback } from "../app/api/secrets/dropbox/callback/route";

import {
  DROPBOX_CALLBACK_PATH,
  DROPBOX_OAUTH_COOKIE,
  decodeDropboxCookie,
  encodeDropboxCookie,
} from "./dropbox-authorize";
import { readDropboxOutcome } from "./dropbox-outcome";
import { DROPBOX_HELD_COOKIE, DROPBOX_HELD_PATH } from "./dropbox-hold";
import { ACCESS_TOKEN_COOKIE } from "./session-cookie";

afterEach(() => vi.unstubAllGlobals());

const ORIGIN = "http://localhost:3000";
const SECRET_ID = "7f1c2a9e-3b4d-4e5f-8a6b-0c1d2e3f4a5b";

function stubBackend(response: Response) {
  const upstream = vi.fn<typeof fetch>().mockResolvedValue(response);
  vi.stubGlobal("fetch", upstream);
  return upstream;
}

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function startRequest(path: string, body: unknown, org: string | null = "org-1") {
  return new NextRequest(`${ORIGIN}${path}`, {
    method: "POST",
    headers: {
      cookie: `${ACCESS_TOKEN_COOKIE}=access`,
      ...(org ? { "X-Organization-Id": org } : {}),
    },
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
}

function sentBody(upstream: ReturnType<typeof stubBackend>): Record<string, unknown> {
  const raw = upstream.mock.calls[0]?.[1]?.body;
  if (!(raw instanceof ArrayBuffer)) throw new Error("Expected a buffered request body");
  const parsed: unknown = JSON.parse(new TextDecoder().decode(raw));
  if (parsed === null || typeof parsed !== "object") throw new Error("Expected an object");
  return Object.fromEntries(Object.entries(parsed));
}

function cookieFrom(response: Response) {
  const header = response.headers.get("set-cookie") ?? "";
  const value = new RegExp(`${DROPBOX_OAUTH_COOKIE}=([^;]*)`).exec(header)?.[1];
  return { header, decoded: decodeDropboxCookie(value) };
}

const CREATE = {
  app_key: "abcdefghij12345",
  app_secret: "app-secret-value",
  name: "Dropbox",
  description: "Team folders",
  visibility: "org",
  return_to: "/vault",
};

describe("the cookie", () => {
  it("round-trips the nonce, the organization and the return path", () => {
    const value = {
      mode: "create" as const,
      nonce: "n".repeat(43),
      organizationId: "org-1",
      returnPath: "/pl/vault",
    };
    expect(decodeDropboxCookie(encodeDropboxCookie(value))).toEqual(value);
    expect(decodeDropboxCookie(encodeDropboxCookie({ ...value, organizationId: null }))).toEqual({
      ...value,
      organizationId: null,
    });
  });

  it.each([
    undefined,
    "",
    "not base64 json !!",
    Buffer.from("[1]").toString("base64url"),
    Buffer.from(JSON.stringify({ n: 5, o: null, r: "/vault" })).toString("base64url"),
    Buffer.from(JSON.stringify({ n: "n", o: 7, r: "/vault" })).toString("base64url"),
  ])("reads %j as no cookie at all", (raw) => {
    expect(decodeDropboxCookie(raw)).toBeNull();
  });
});

describe("starting an authorization", () => {
  it("merges the nonce into the posted fields and drops the return path", async () => {
    const upstream = stubBackend(jsonResponse({ authorization_url: "https://www.dropbox.com/x" }));

    const response = await authorize(startRequest("/api/secrets/dropbox/authorize", CREATE));

    expect(response.status).toBe(200);
    expect(upstream.mock.calls[0]?.[0]).toMatch(/\/api\/v1\/secrets\/dropbox\/authorize$/);
    const headers = new Headers(upstream.mock.calls[0]?.[1]?.headers);
    expect(headers.get("authorization")).toBe("Bearer access");
    expect(headers.get("X-Organization-Id")).toBe("org-1");
    const body = sentBody(upstream);
    expect(body).toMatchObject({
      app_key: CREATE.app_key,
      app_secret: CREATE.app_secret,
      name: "Dropbox",
      visibility: "org",
    });
    expect(body.return_to).toBeUndefined();
    expect(String(body.browser_nonce)).toMatch(/^[A-Za-z0-9_-]{43}$/);
  });

  it("keeps the nonce, the organization and the page in an HttpOnly cookie on the callback path", async () => {
    const upstream = stubBackend(jsonResponse({ authorization_url: "https://www.dropbox.com/x" }));

    const response = await authorize(
      startRequest("/api/secrets/dropbox/authorize", { ...CREATE, return_to: "/pl/vault" }),
    );

    const { header, decoded } = cookieFrom(response);
    expect(decoded).toEqual({
      mode: "create",
      nonce: sentBody(upstream).browser_nonce,
      organizationId: "org-1",
      returnPath: "/pl/vault",
    });
    expect(header).toContain("HttpOnly");
    expect(header).toContain("SameSite=lax");
    expect(header).toContain(`Path=${DROPBOX_CALLBACK_PATH}`);
    expect(header).toContain("Max-Age=900");
    expect(response.headers.get("cache-control")).toBe("no-store");
  });

  it.each(["https://evil.example/vault", "//evil.example", "/\\evil.example", "vault", 5, null])(
    "returns to /vault, not %j",
    async (returnTo) => {
      stubBackend(jsonResponse({ authorization_url: "https://www.dropbox.com/x" }));

      const response = await authorize(
        startRequest("/api/secrets/dropbox/authorize", { ...CREATE, return_to: returnTo }),
      );

      expect(cookieFrom(response).decoded?.returnPath).toBe("/vault");
    },
  );

  it("remembers no organization when the browser sent none", async () => {
    stubBackend(jsonResponse({ authorization_url: "https://www.dropbox.com/x" }));

    const response = await authorize(startRequest("/api/secrets/dropbox/authorize", CREATE, null));

    expect(cookieFrom(response).decoded?.organizationId).toBeNull();
  });

  it("leaves no cookie behind when the backend refuses the start", async () => {
    stubBackend(jsonResponse({ error: { code: "ALREADY_EXISTS" } }, 409));

    const response = await authorize(startRequest("/api/secrets/dropbox/authorize", CREATE));

    expect(response.status).toBe(409);
    expect(response.headers.get("set-cookie")).toBeNull();
  });

  it.each(["not json", "[1]", "null"])("refuses an unreadable body %j with a code", async (raw) => {
    const upstream = stubBackend(jsonResponse({}));

    const response = await authorize(startRequest("/api/secrets/dropbox/authorize", raw));

    expect(response.status).toBe(400);
    expect(await response.json()).toEqual({ code: "AUTHORIZATION_FAILED" });
    expect(upstream).not.toHaveBeenCalled();
  });

  it("starts a credential's renewal at its own backend route and sends only the nonce", async () => {
    const upstream = stubBackend(jsonResponse({ authorization_url: "https://www.dropbox.com/y" }));

    const response = await reauthorize(
      startRequest("/api/secrets/dropbox/reauthorize", {
        secret_id: SECRET_ID,
        return_to: "/vault",
        app_secret: "must-not-travel",
      }),
    );

    expect(response.status).toBe(200);
    expect(upstream.mock.calls[0]?.[0]).toMatch(
      new RegExp(`/api/v1/secrets/${SECRET_ID}/dropbox/authorize$`),
    );
    expect(Object.keys(sentBody(upstream))).toEqual(["browser_nonce"]);
    expect(cookieFrom(response).decoded?.returnPath).toBe("/vault");
    expect(cookieFrom(response).decoded?.mode).toBe("reauthorize");
  });

  it.each([undefined, 5, "../../me", `${SECRET_ID}/x`])(
    "refuses a renewal of %j without calling the backend",
    async (secretId) => {
      const upstream = stubBackend(jsonResponse({}));

      const response = await reauthorize(
        startRequest("/api/secrets/dropbox/reauthorize", { secret_id: secretId }),
      );

      expect(response.status).toBe(400);
      expect(upstream).not.toHaveBeenCalled();
    },
  );

  it("answers 401 with a code when there is no session", async () => {
    const response = await authorize(
      new NextRequest(`${ORIGIN}/api/secrets/dropbox/authorize`, {
        method: "POST",
        body: JSON.stringify(CREATE),
      }),
    );

    expect(response.status).toBe(401);
    expect(response.headers.get("set-cookie")).toBeNull();
  });
});

describe("Dropbox's redirect", () => {
  const cookie = encodeDropboxCookie({
    mode: "reauthorize",
    nonce: "n".repeat(43),
    organizationId: "org-1",
    returnPath: "/pl/vault",
  });

  function arrival(query: string, cookies: Record<string, string> = {}) {
    const jar = Object.entries({
      [ACCESS_TOKEN_COOKIE]: "access",
      [DROPBOX_OAUTH_COOKIE]: cookie,
      ...cookies,
    })
      .map(([name, value]) => `${name}=${value}`)
      .join("; ");
    return new NextRequest(`${ORIGIN}${DROPBOX_CALLBACK_PATH}?${query}`, {
      headers: { cookie: jar },
    });
  }

  function location(response: Response) {
    return response.headers.get("location");
  }

  function clearsTheCookie(response: Response) {
    const header = response.headers.get("set-cookie") ?? "";
    return header.includes(`${DROPBOX_OAUTH_COOKIE}=;`) && header.includes("Max-Age=0");
  }

  it("hands the code, the state and the nonce to the backend and goes back", async () => {
    const upstream = stubBackend(
      jsonResponse({ credential: {}, hold: null, previous_authorization: null }),
    );

    const response = await callback(arrival(`code=abc&state=${"s".repeat(43)}`));

    expect(response.status).toBe(307);
    expect(location(response)).toBe("/pl/vault?dropbox=authorized");
    expect(clearsTheCookie(response)).toBe(true);
    expect(upstream.mock.calls[0]?.[0]).toMatch(/\/api\/v1\/secrets\/dropbox\/callback$/);
    const init = upstream.mock.calls[0]?.[1];
    const headers = new Headers(init?.headers);
    expect(headers.get("authorization")).toBe("Bearer access");
    expect(headers.get("X-Organization-Id")).toBe("org-1");
    expect(JSON.parse(String(init?.body))).toEqual({
      state: "s".repeat(43),
      code: "abc",
      browser_nonce: "n".repeat(43),
    });
  });

  it("keeps a new credential's grant on hold: the reference is a cookie, never in the URL", async () => {
    const handle = "h".repeat(43);
    stubBackend(jsonResponse({ credential: null, hold: handle, previous_authorization: null }));

    const response = await callback(arrival("code=abc&state=xyz"));

    expect(location(response)).toBe("/pl/vault?dropbox=held");
    expect(location(response)).not.toContain(handle);
    expect(clearsTheCookie(response)).toBe(true);
    const header = response.headers.get("set-cookie") ?? "";
    expect(header).toContain(`${DROPBOX_HELD_COOKIE}=${handle}`);
    expect(header).toContain("HttpOnly");
    expect(header).toContain("SameSite=lax");
    expect(header).toContain(`Path=${DROPBOX_HELD_PATH}`);
    expect(header).toContain("Max-Age=900");
  });

  it("says what became of the earlier authorization", async () => {
    stubBackend(jsonResponse({ previous_authorization: "revoking" }));

    const response = await callback(arrival("code=abc&state=xyz"));

    expect(location(response)).toBe("/pl/vault?dropbox=authorized&previous=revoking");
    expect(readDropboxOutcome(new URL(location(response) ?? "", ORIGIN).search)).toEqual({
      outcome: "authorized",
      previous: "revoking",
      flow: null,
    });
  });

  it("calls a denied consent declined, and forwards none of Dropbox's words", async () => {
    const upstream = stubBackend(jsonResponse({}));

    const response = await callback(
      arrival(
        "error=access_denied&error_description=The+user+said+%3Cscript%3E&state=" + "s".repeat(43),
      ),
    );

    expect(location(response)).toBe("/pl/vault?dropbox=declined");
    expect(location(response)).not.toContain("script");
    expect(clearsTheCookie(response)).toBe(true);
    expect(upstream).not.toHaveBeenCalled();
  });

  it("calls any other error failed", async () => {
    const response = await callback(arrival("error=server_error&error_description=secret+words"));

    expect(location(response)).toBe("/pl/vault?dropbox=failed");
    expect(location(response)).not.toContain("secret");
  });

  it.each([
    ["no code", "state=xyz", {}],
    ["no state", "code=abc", {}],
    ["no cookie of ours", "code=abc&state=xyz", { [DROPBOX_OAUTH_COOKIE]: "" }],
    ["a cookie that is not ours", "code=abc&state=xyz", { [DROPBOX_OAUTH_COOKIE]: "garbage!!" }],
    ["no session", "code=abc&state=xyz", { [ACCESS_TOKEN_COOKIE]: "" }],
  ])("is failed with %s, without calling the backend", async (_name, query, cookies) => {
    const upstream = stubBackend(jsonResponse({}));

    const response = await callback(arrival(query, cookies));

    expect(location(response)).toMatch(/\?dropbox=failed$/);
    expect(clearsTheCookie(response)).toBe(true);
    expect(upstream).not.toHaveBeenCalled();
  });

  it.each([
    ["expired", 400, "expired"],
    ["other_account", 400, "other_account"],
    ["no_refresh_token", 400, "no_refresh_token"],
    ["refused", 400, "refused"],
    ["unreachable", 400, "unreachable"],
    ["permission", 403, "failed"],
    ["authorized", 400, "failed"],
    ["held", 400, "failed"],
    ["declined", 400, "failed"],
    ["made up", 400, "failed"],
  ])("maps the refusal code %s to %s", async (code, status, outcome) => {
    stubBackend(
      jsonResponse({ error: { message: "Dropbox said sl.x", details: { code } } }, status),
    );

    const response = await callback(arrival("code=abc&state=xyz"));

    expect(location(response)).toBe(`/pl/vault?dropbox=${outcome}`);
    expect(location(response)).not.toContain("sl.x");
  });

  it("maps a credential that is gone to missing", async () => {
    stubBackend(jsonResponse({ error: { code: "NOT_FOUND" } }, 404));

    const response = await callback(arrival("code=abc&state=xyz"));

    expect(location(response)).toBe("/pl/vault?dropbox=missing");
  });

  it.each([
    ["an unreadable body", new Response("<html>", { status: 502 })],
    ["a body with no envelope", jsonResponse({ detail: "x" }, 500)],
    ["an envelope with no details", jsonResponse({ error: {} }, 400)],
  ])("is failed on %s", async (_name, answer) => {
    stubBackend(answer);

    const response = await callback(arrival("code=abc&state=xyz"));

    expect(location(response)).toBe("/pl/vault?dropbox=failed");
  });

  it("is failed when the backend cannot be reached", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockRejectedValue(new TypeError("down")));

    const response = await callback(arrival("code=abc&state=xyz"));

    expect(location(response)).toBe("/pl/vault?dropbox=failed");
  });

  describe("a new credential's authorization", () => {
    const create = encodeDropboxCookie({
      mode: "create",
      nonce: "n".repeat(43),
      organizationId: "org-1",
      returnPath: "/pl/vault",
    });
    const asCreate = (query: string, cookies: Record<string, string> = {}) =>
      arrival(query, { [DROPBOX_OAUTH_COOKIE]: create, ...cookies });

    it.each([
      ["a denied consent", "error=access_denied", "declined"],
      ["any other Dropbox error", "error=server_error&error_description=words", "failed"],
    ])("says it was a create flow on %s", async (_name, query, outcome) => {
      const response = await callback(asCreate(query));

      expect(location(response)).toBe(`/pl/vault?dropbox=${outcome}&flow=create`);
      expect(location(response)).not.toContain("words");
    });

    it.each([
      ["expired", "expired"],
      ["refused", "refused"],
      ["unreachable", "unreachable"],
      ["no_refresh_token", "no_refresh_token"],
      ["permission", "failed"],
    ])("says it was a create flow when the backend refuses with %s", async (code, outcome) => {
      stubBackend(
        jsonResponse({ error: { code: "BAD_REQUEST", message: "x", details: { code } } }, 400),
      );

      const response = await callback(asCreate("code=abc&state=xyz"));

      expect(location(response)).toBe(`/pl/vault?dropbox=${outcome}&flow=create`);
    });

    it("says it was a create flow when the callback is missing what it needs", async () => {
      const response = await callback(asCreate("code=abc", { [ACCESS_TOKEN_COOKIE]: "" }));

      expect(location(response)).toBe("/pl/vault?dropbox=failed&flow=create");
    });

    it("does not mark a held grant as a failure", async () => {
      stubBackend(jsonResponse({ credential: null, hold: "h".repeat(43) }));

      const response = await callback(asCreate("code=abc&state=xyz"));

      expect(location(response)).toBe("/pl/vault?dropbox=held");
    });
  });

  it("marks no flow on a renewal's failure, which keeps its toast", async () => {
    const response = await callback(arrival("error=access_denied"));

    expect(location(response)).toBe("/pl/vault?dropbox=declined");
  });

  it("goes to /vault when the remembered page is not this app's", async () => {
    const hostile = encodeDropboxCookie({
      mode: null,
      nonce: "n",
      organizationId: null,
      returnPath: "https://evil.example/",
    });
    stubBackend(jsonResponse({ previous_authorization: null }));

    const response = await callback(
      arrival("code=abc&state=xyz", { [DROPBOX_OAUTH_COOKIE]: hostile }),
    );

    expect(location(response)).toBe("/vault?dropbox=authorized");
  });

  it("joins the outcome to a return path that already has a query", async () => {
    const withQuery = encodeDropboxCookie({
      mode: null,
      nonce: "n",
      organizationId: null,
      returnPath: "/vault?tab=keys",
    });

    const response = await callback(
      arrival("error=access_denied", { [DROPBOX_OAUTH_COOKIE]: withQuery }),
    );

    expect(location(response)).toBe("/vault?tab=keys&dropbox=declined");
  });
});

describe("reading an outcome", () => {
  it("believes only the names it knows", () => {
    expect(readDropboxOutcome("?dropbox=authorized&previous=revoking")).toEqual({
      outcome: "authorized",
      previous: "revoking",
      flow: null,
    });
    expect(readDropboxOutcome("?dropbox=authorized&previous=revoked")?.previous).toBeNull();
    expect(readDropboxOutcome("?dropbox=authorized&previous=whatever")).toEqual({
      outcome: "authorized",
      previous: null,
      flow: null,
    });
    expect(readDropboxOutcome("?dropbox=refused&flow=create")?.flow).toBe("create");
    expect(readDropboxOutcome("?dropbox=refused&flow=anything")?.flow).toBeNull();
    expect(readDropboxOutcome("?dropbox=<script>")).toBeNull();
    expect(readDropboxOutcome("")).toBeNull();
  });
});
