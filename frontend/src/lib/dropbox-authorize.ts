import { randomBytes } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";

import { DROPBOX_HELD_COOKIE, DROPBOX_HELD_PATH } from "@/lib/dropbox-hold";
import { isDropboxOutcome, type DropboxOutcome } from "@/lib/dropbox-outcome";
import { platformProxy } from "@/lib/platform-proxy";
import { isSafeReturnPath } from "@/lib/safe-return-path";
import { BackendApiError, backendFetch, bffRefusal } from "@/lib/server-api";
import { ACCESS_TOKEN_COOKIE, secureCookies } from "@/lib/session-cookie";

/**
 * The browser's half of authorizing a Dropbox app.
 *
 * The backend starts the authorization and finishes it; these two handlers carry
 * what only a browser holds. At the start they mint a nonce and keep it, with the
 * organization and the page to come back to, in an HttpOnly cookie scoped to the
 * callback path. At the callback they present that nonce to the backend, which
 * refuses a code that was not started from this browser. The organization is in
 * the cookie because Dropbox's redirect carries no `X-Organization-Id`, and
 * without it a member of several organizations would finish in the wrong one.
 */
export const DROPBOX_OAUTH_COOKIE = `${ACCESS_TOKEN_COOKIE}_dropbox_oauth`;
export const DROPBOX_CALLBACK_PATH = "/api/secrets/dropbox/callback";

const DEFAULT_RETURN = "/vault";
const COOKIE_SECONDS = 900;
const ORG_HEADER = "X-Organization-Id";
const SECRET_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

interface PendingAuthorization {
  /** What the person started: a new credential has a dialog to come back to, a renewal has none. */
  mode: "create" | "reauthorize" | null;
  nonce: string;
  organizationId: string | null;
  returnPath: string;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

/** The cookie's value: the nonce, organization and return path, as base64url JSON. */
export function encodeDropboxCookie(pending: PendingAuthorization): string {
  return Buffer.from(
    JSON.stringify({
      n: pending.nonce,
      o: pending.organizationId,
      r: pending.returnPath,
      m: pending.mode,
    }),
  ).toString("base64url");
}

/** What a cookie holds, or null for one that is missing or not ours. */
export function decodeDropboxCookie(raw: string | undefined): PendingAuthorization | null {
  if (!raw) return null;
  try {
    const parsed: unknown = JSON.parse(Buffer.from(raw, "base64url").toString("utf8"));
    if (!isRecord(parsed)) return null;
    const { n, o, r, m } = parsed;
    if (typeof n !== "string" || typeof r !== "string") return null;
    if (o !== null && typeof o !== "string") return null;
    const mode = m === "create" || m === "reauthorize" ? m : null;
    return { mode, nonce: n, organizationId: o, returnPath: r };
  } catch {
    return null;
  }
}

/**
 * Start an authorization: forward the posted fields with a fresh nonce merged in.
 *
 * `create` forwards what a new credential needs (app key, secret, name…);
 * `reauthorize` takes `{ secret_id }` and starts the renewal of that credential. The
 * nonce is the browser's alone - it is written to the cookie only after the backend
 * accepted the start, so a refused one leaves nothing behind.
 */
export async function startDropboxAuthorize(
  request: NextRequest,
  mode: "create" | "reauthorize",
): Promise<Response> {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return bffRefusal("AUTHORIZATION_FAILED", 400);
  }
  if (!isRecord(body)) return bffRefusal("AUTHORIZATION_FAILED", 400);
  const { return_to: returnTo, secret_id: secretId, ...fields } = body;
  const origin = request.nextUrl.origin;
  const candidate = typeof returnTo === "string" ? returnTo : null;
  const returnPath = isSafeReturnPath(candidate, origin) ? candidate : DEFAULT_RETURN;
  const nonce = randomBytes(32).toString("base64url");

  let target = request.url;
  let payload: Record<string, unknown> = { ...fields, browser_nonce: nonce };
  if (mode === "reauthorize") {
    if (typeof secretId !== "string" || !SECRET_ID.test(secretId)) {
      return bffRefusal("AUTHORIZATION_FAILED", 400);
    }
    target = new URL(`/api/secrets/${secretId}/dropbox/authorize`, request.url).toString();
    payload = { browser_nonce: nonce };
  }

  const headers = new Headers(request.headers);
  headers.set("content-type", "application/json");
  headers.delete("content-length");
  const upstream = await platformProxy().POST(
    new NextRequest(target, { method: "POST", headers, body: JSON.stringify(payload) }),
  );
  const response = new NextResponse(upstream.body, {
    status: upstream.status,
    headers: upstream.headers,
  });
  if (upstream.ok) {
    response.cookies.set(
      DROPBOX_OAUTH_COOKIE,
      encodeDropboxCookie({
        mode,
        nonce,
        organizationId: request.headers.get(ORG_HEADER),
        returnPath,
      }),
      {
        httpOnly: true,
        sameSite: "lax",
        secure: secureCookies(request),
        path: DROPBOX_CALLBACK_PATH,
        maxAge: COOKIE_SECONDS,
      },
    );
  }
  return response;
}

/** The code the backend refused with, when it is one the vault page has copy for. */
function refusalOutcome(error: unknown): DropboxOutcome {
  if (!(error instanceof BackendApiError)) return "failed";
  if (error.status === 404) return "missing";
  const envelope = isRecord(error.data) ? error.data.error : null;
  const details = isRecord(envelope) ? envelope.details : null;
  const code = isRecord(details) ? details.code : null;
  return isDropboxOutcome(code) && !["authorized", "held", "declined"].includes(code)
    ? code
    : "failed";
}

/**
 * Dropbox's redirect target: hand the code to the backend, then go back to the vault.
 *
 * Every answer is a relative `Location` (the browser resolves it against the address
 * it asked for; this process only knows the address it binds to, #1528) and clears
 * the cookie, so one consent never steers the next. Dropbox's own `error_description`
 * is never forwarded: the outcome is a name from `DROPBOX_OUTCOMES`, and the page
 * writes the sentence.
 */
export async function finishDropboxAuthorize(request: NextRequest): Promise<Response> {
  const pending = decodeDropboxCookie(request.cookies.get(DROPBOX_OAUTH_COOKIE)?.value);
  const origin = request.nextUrl.origin;
  const back = isSafeReturnPath(pending?.returnPath, origin) ? pending.returnPath : DEFAULT_RETURN;
  const answer = (query: string): NextResponse => {
    const response = new NextResponse(null, {
      status: 307,
      headers: { Location: `${back}${back.includes("?") ? "&" : "?"}${query}` },
    });
    response.cookies.set(DROPBOX_OAUTH_COOKIE, "", { path: DROPBOX_CALLBACK_PATH, maxAge: 0 });
    return response;
  };

  // A new credential comes back to its dialog on any failure, so the answer says which
  // flow this was; a renewal has no dialog and keeps its toast.
  const failed = (outcome: DropboxOutcome) =>
    answer(`dropbox=${outcome}${pending?.mode === "create" ? "&flow=create" : ""}`);

  const params = request.nextUrl.searchParams;
  const denied = params.get("error");
  if (denied !== null) {
    // The pending state is left to expire: Dropbox sent no code to spend.
    return failed(denied === "access_denied" ? "declined" : "failed");
  }
  const code = params.get("code");
  const state = params.get("state");
  const accessToken = request.cookies.get(ACCESS_TOKEN_COOKIE)?.value;
  if (!code || !state || !pending || !accessToken) return failed("failed");

  try {
    const result = await backendFetch<{
      hold: string | null;
      previous_authorization: string | null;
    }>("/api/v1/secrets/dropbox/callback", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${accessToken}`,
        ...(pending.organizationId ? { [ORG_HEADER]: pending.organizationId } : {}),
      },
      body: JSON.stringify({ state, code, browser_nonce: pending.nonce }),
    });
    if (result?.hold) {
      // A new credential waits for its name: the reference to it stays in a cookie the
      // page's script cannot read, and the URL says only that something is held.
      const held = answer("dropbox=held");
      held.cookies.set(DROPBOX_HELD_COOKIE, result.hold, {
        httpOnly: true,
        sameSite: "lax",
        secure: secureCookies(request),
        path: DROPBOX_HELD_PATH,
        maxAge: COOKIE_SECONDS,
      });
      return held;
    }
    const previous = result?.previous_authorization;
    return answer(
      `dropbox=authorized${previous ? `&previous=${encodeURIComponent(previous)}` : ""}`,
    );
  } catch (error) {
    return failed(refusalOutcome(error));
  }
}
