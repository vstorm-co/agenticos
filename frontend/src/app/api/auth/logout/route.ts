import { NextRequest } from "next/server";

import {
  BackendApiError,
  backendFetch,
  bffJson,
  forwardedFor,
  forwardRateLimit,
} from "@/lib/server-api";
import { ACCESS_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE, secureCookies } from "@/lib/session-cookie";

/**
 * How long sign-out waits for the backend to revoke the refresh token. Past it
 * the cookies are cleared anyway: Sign out's own fallback calls this route again,
 * and a route that only answers once the backend does would leave the browser's
 * session in place behind a backend that never answers.
 */
export const BACKEND_LOGOUT_DEADLINE_MS = 5_000;

export async function POST(request: NextRequest) {
  const refreshToken = request.cookies.get(REFRESH_TOKEN_COOKIE)?.value;

  if (refreshToken) {
    try {
      await backendFetch("/api/v1/auth/logout", {
        method: "POST",
        headers: { ...forwardedFor(request) },
        body: JSON.stringify({ refresh_token: refreshToken }),
        signal: AbortSignal.timeout(BACKEND_LOGOUT_DEADLINE_MS),
      });
    } catch (error) {
      // A rate limit is the one failure the cookies must survive. Every other
      // one means the refresh token is already worthless - expired, revoked,
      // unknown - so clearing the jar loses nothing. A 429 means the backend
      // never looked at it: dropping the browser's only copy would leave a
      // token valid until expiry that nobody can revoke any more, and the
      // caller no way to retry (#1047).
      if (error instanceof BackendApiError && error.status === 429) {
        return forwardRateLimit(error);
      }
      // Ignore - we still want to clear the client cookies even if the
      // server-side invalidation fails (e.g. token already expired).
      if (!(error instanceof BackendApiError)) {
        // i18n-exempt: a log line for the server console, never rendered.
        console.error("Logout backend call failed:", error);
      }
    }
  }

  const response = bffJson({ ok: true });

  response.cookies.set(ACCESS_TOKEN_COOKIE, "", {
    httpOnly: true,
    secure: secureCookies(request),
    sameSite: "lax",
    maxAge: 0,
    path: "/",
  });
  response.cookies.set(REFRESH_TOKEN_COOKIE, "", {
    httpOnly: true,
    secure: secureCookies(request),
    sameSite: "lax",
    maxAge: 0,
    path: "/",
  });

  return response;
}
