import type { NextRequest, NextResponse } from "next/server";

// App-specific names avoid overwriting another app's cookies on the same host.
/** Local Compose instances share localhost, so each gets its own session-cookie names. */
export function sessionCookieName(
  kind: "access_token" | "refresh_token",
  namespace?: string,
): string {
  if (!namespace) return `agenticos_${kind}`;
  // i18n-exempt: server startup configuration error for deployment operators
  if (!/^[a-z0-9-]{1,48}$/.test(namespace)) throw new Error("Invalid session cookie namespace");
  return `agenticos_${namespace}_${kind}`;
}
export const ACCESS_TOKEN_COOKIE = sessionCookieName(
  "access_token",
  process.env.SESSION_COOKIE_NAMESPACE,
);
export const REFRESH_TOKEN_COOKIE = sessionCookieName(
  "refresh_token",
  process.env.SESSION_COOKIE_NAMESPACE,
);

/**
 * Whether a session cookie set in answer to this request may carry `Secure`.
 *
 * `NODE_ENV === "production"` used to decide it, which made a production build
 * served over plain HTTP - `make dev-frontend`, opened at `http://localhost:3000`
 * - set cookies WebKit then discards: Safari, and every WKWebView including the
 * desktop shell's, does not extend to the `Secure` attribute the localhost
 * exception Chrome and Firefox make. The login answered 200 and every request
 * after it was "Not authenticated", with nothing in any log.
 *
 * The scheme the visitor is on is the question. Behind the bundled proxy the
 * request arrives over HTTP with `X-Forwarded-Proto: https`, so that header wins
 * when present, first hop first.
 */
export function secureCookies(request: NextRequest): boolean {
  const forwarded = request.headers.get("x-forwarded-proto");
  const scheme =
    forwarded === null
      ? request.nextUrl.protocol.slice(0, -1)
      : forwarded.replace(/,.*$/, "").trim();
  return scheme === "https";
}

/** Install the session only after the backend has issued both tokens. */
export function setSessionCookies(
  request: NextRequest,
  response: NextResponse,
  accessToken: string,
  refreshToken: string,
): void {
  const options = {
    httpOnly: true,
    secure: secureCookies(request),
    sameSite: "lax",
    path: "/",
  } as const;
  response.cookies.set(ACCESS_TOKEN_COOKIE, accessToken, { ...options, maxAge: 60 * 15 });
  response.cookies.set(REFRESH_TOKEN_COOKIE, refreshToken, {
    ...options,
    maxAge: 60 * 60 * 24 * 7,
  });
}
