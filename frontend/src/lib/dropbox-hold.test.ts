import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { GET as read, POST as save } from "../app/api/secrets/dropbox/held/route";
import { POST as discard } from "../app/api/secrets/dropbox/held/discard/route";

import { DROPBOX_HELD_COOKIE, DROPBOX_HELD_PATH } from "./dropbox-hold";
import { ACCESS_TOKEN_COOKIE } from "./session-cookie";

afterEach(() => vi.unstubAllGlobals());

const ORIGIN = "http://localhost:3000";
const HOLD = "h".repeat(43);

function stub(status: number, body: unknown = {}) {
  const upstream = vi.fn<typeof fetch>().mockResolvedValue(
    new Response(status === 204 ? null : JSON.stringify(body), {
      status,
      headers: { "content-type": "application/json" },
    }),
  );
  vi.stubGlobal("fetch", upstream);
  return upstream;
}

function request(
  path: string,
  method: "GET" | "POST",
  options: { body?: unknown; held?: boolean },
) {
  const held = options.held ?? true;
  return new NextRequest(`${ORIGIN}${path}`, {
    method,
    headers: {
      cookie: `${ACCESS_TOKEN_COOKIE}=access${held ? `; ${DROPBOX_HELD_COOKIE}=${HOLD}` : ""}`,
      "X-Organization-Id": "org-1",
    },
    body:
      options.body === undefined
        ? undefined
        : typeof options.body === "string"
          ? options.body
          : JSON.stringify(options.body),
  });
}

function sent(upstream: ReturnType<typeof stub>): Record<string, unknown> {
  const raw = upstream.mock.calls[0]?.[1]?.body;
  if (!(raw instanceof ArrayBuffer)) throw new Error("Expected a buffered request body");
  return JSON.parse(new TextDecoder().decode(raw));
}

function clears(response: Response) {
  const header = response.headers.get("set-cookie") ?? "";
  return (
    header.includes(`${DROPBOX_HELD_COOKIE}=;`) &&
    header.includes("Max-Age=0") &&
    header.includes(`Path=${DROPBOX_HELD_PATH}`)
  );
}

describe("reading what was typed before authorizing", () => {
  it("asks the backend, with the organization, when a grant is held", async () => {
    const upstream = stub(200, { name: "Dropbox" });

    const response = await read(request(DROPBOX_HELD_PATH, "GET", {}));

    expect(response.status).toBe(200);
    expect(upstream.mock.calls[0]?.[0]).toMatch(/\/api\/v1\/secrets\/dropbox\/held\/read$/);
    expect(sent(upstream)).toEqual({ hold: HOLD });
    expect(new Headers(upstream.mock.calls[0]?.[1]?.headers).get("X-Organization-Id")).toBe(
      "org-1",
    );
  });

  it("answers 404 without asking when nothing is held", async () => {
    const upstream = stub(200);

    const response = await read(request(DROPBOX_HELD_PATH, "GET", { held: false }));

    expect(response.status).toBe(404);
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(upstream).not.toHaveBeenCalled();
  });
});

describe("saving the held grant", () => {
  it("sends the reference from the cookie, whatever the body says", async () => {
    const upstream = stub(201, { id: "s1" });

    const response = await save(
      request(DROPBOX_HELD_PATH, "POST", {
        body: { name: "Team", description: null, visibility: "org", hold: "x".repeat(43) },
      }),
    );

    expect(response.status).toBe(201);
    expect(sent(upstream)).toEqual({
      name: "Team",
      description: null,
      visibility: "org",
      hold: HOLD,
    });
    expect(response.headers.get("set-cookie")).toBeNull();
  });

  it("keeps the cookie when the backend refuses, so the name can be fixed", async () => {
    stub(409, { error: { code: "ALREADY_EXISTS" } });

    const response = await save(request(DROPBOX_HELD_PATH, "POST", { body: { name: "Taken" } }));

    expect(response.status).toBe(409);
    expect(response.headers.get("set-cookie")).toBeNull();
  });

  it("says expired, without asking, when there is no cookie", async () => {
    const upstream = stub(201);

    const response = await save(
      request(DROPBOX_HELD_PATH, "POST", { body: { name: "Team" }, held: false }),
    );

    expect(response.status).toBe(400);
    expect((await response.json()).error.details).toEqual({ code: "expired" });
    expect(upstream).not.toHaveBeenCalled();
  });

  it.each(["not json", "[1]", "null"])("refuses an unreadable body %j", async (body) => {
    const upstream = stub(201);

    const response = await save(request(DROPBOX_HELD_PATH, "POST", { body }));

    expect(response.status).toBe(400);
    expect(await response.json()).toEqual({ code: "AUTHORIZATION_FAILED" });
    expect(upstream).not.toHaveBeenCalled();
  });
});

describe("discarding the held grant", () => {
  const holdId = "displayed-hold-id";

  it("sends the displayed grant and leaves a possibly newer cookie untouched", async () => {
    const upstream = stub(204);

    const response = await discard(
      request(`${DROPBOX_HELD_PATH}/discard`, "POST", {
        body: { hold_id: holdId, hold: "script-supplied-handle" },
      }),
    );

    expect(response.status).toBe(204);
    expect(upstream.mock.calls[0]?.[0]).toMatch(/\/api\/v1\/secrets\/dropbox\/held\/discard$/);
    expect(sent(upstream)).toEqual({ hold: HOLD, hold_id: holdId });
    expect(clears(response)).toBe(false);
  });

  it("leaves the cookie untouched when the backend fails", async () => {
    stub(500);

    const response = await discard(
      request(`${DROPBOX_HELD_PATH}/discard`, "POST", { body: { hold_id: holdId } }),
    );

    expect(clears(response)).toBe(false);
  });

  it.each(["not json", {}, { hold_id: 1 }])("refuses an invalid discard body %j", async (body) => {
    const upstream = stub(204);
    const response = await discard(request(`${DROPBOX_HELD_PATH}/discard`, "POST", { body }));

    expect(response.status).toBe(400);
    expect(await response.json()).toEqual({ code: "AUTHORIZATION_FAILED" });
    expect(upstream).not.toHaveBeenCalled();
  });

  it("is a quiet 204 without asking when nothing is held", async () => {
    const upstream = stub(204);

    const response = await discard(
      request(`${DROPBOX_HELD_PATH}/discard`, "POST", { body: {}, held: false }),
    );

    expect(response.status).toBe(204);
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(upstream).not.toHaveBeenCalled();
  });
});
