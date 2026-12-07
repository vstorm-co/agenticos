import { NextRequest, NextResponse } from "next/server";

import { platformProxy } from "@/lib/platform-proxy";
import { bffJson, bffRefusal } from "@/lib/server-api";
import { ACCESS_TOKEN_COOKIE } from "@/lib/session-cookie";

/**
 * The browser's half of a Dropbox grant that waits to be saved.
 *
 * After consent the backend keeps the new grant sealed and answers the callback with
 * a reference to it. That reference lives in this HttpOnly cookie, never in the URL
 * or the page's script: these routes are the only code that reads it, and they add it
 * to what they forward, so a page cannot name another reference or learn this one. The
 * cookie's path covers the read, the save and the discard.
 */
export const DROPBOX_HELD_COOKIE = `${ACCESS_TOKEN_COOKIE}_dropbox_held`;
export const DROPBOX_HELD_PATH = "/api/secrets/dropbox/held";

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function forward(request: NextRequest, payload: unknown, target: string = request.url) {
  const headers = new Headers(request.headers);
  headers.set("content-type", "application/json");
  headers.delete("content-length");
  return platformProxy().POST(
    new NextRequest(target, { method: "POST", headers, body: JSON.stringify(payload) }),
  );
}

/** What was typed before authorizing; 404 without asking the backend when no grant is held. */
export async function readDropboxHold(request: NextRequest): Promise<Response> {
  const hold = request.cookies.get(DROPBOX_HELD_COOKIE)?.value;
  if (!hold) return bffJson({}, { status: 404 });
  // The backend wants the reference with the read, as a body so it stays out of URLs.
  const target = new URL(`${DROPBOX_HELD_PATH}/read`, request.url).toString();
  return forward(request, { hold }, target);
}

/**
 * Save the held grant as a credential named and shared as the body says.
 *
 * The reference comes from the cookie and overrides anything the body carries.
 * The backend consumes the grant on save. Let the cookie expire so a delayed
 * response cannot clear a new grant opened in another tab.
 */
export async function saveDropboxHold(request: NextRequest): Promise<Response> {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return bffRefusal("AUTHORIZATION_FAILED", 400);
  }
  if (!isRecord(body)) return bffRefusal("AUTHORIZATION_FAILED", 400);
  const hold = request.cookies.get(DROPBOX_HELD_COOKIE)?.value;
  if (!hold) {
    // The shape the backend refuses with, so the page treats it as an expired hold.
    return bffJson(
      { error: { code: "BAD_REQUEST", message: "expired", details: { code: "expired" } } },
      { status: 400 },
    );
  }
  return forward(request, { ...body, hold });
}

/** Ask the backend to revoke the grant the dialog displayed. */
export async function discardDropboxHold(request: NextRequest): Promise<Response> {
  const hold = request.cookies.get(DROPBOX_HELD_COOKIE)?.value;
  if (!hold) {
    return new NextResponse(null, { status: 204, headers: { "Cache-Control": "no-store" } });
  }
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return bffRefusal("AUTHORIZATION_FAILED", 400);
  }
  if (!isRecord(body) || typeof body.hold_id !== "string") {
    return bffRefusal("AUTHORIZATION_FAILED", 400);
  }
  // A second tab may have replaced the cookie by the time this response arrives.
  return forward(request, { hold, hold_id: body.hold_id });
}
