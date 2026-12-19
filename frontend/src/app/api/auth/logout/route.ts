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
 *
 * The deadline ends the wait, never the revocation. Clearing the cookies drops
 * the browser's only copy of the token, so the request keeps running in this
 * process; aborted, a slow backend would leave a copied token valid until expiry.
 */
export const BACKEND_LOGOUT_DEADLINE_MS = 5_000;

const LATE = Symbol("late");

function reportFailure(error: unknown) {
  // An expired, revoked or unknown token answers with an error status, and
  // clearing the jar loses nothing then. Anything else never reached a verdict.
  if (!(error instanceof BackendApiError)) {
    // i18n-exempt: a log line for the server console, never rendered.
    console.error("Logout backend call failed:", error);
  }
}

export async function POST(request: NextRequest) {
  const refreshToken = request.cookies.get(REFRESH_TOKEN_COOKIE)?.value;

  if (refreshToken) {
    const revocation = backendFetch("/api/v1/auth/logout", {
      method: "POST",
      headers: { ...forwardedFor(request) },
      body: JSON.stringify({ refresh_token: refreshToken }),
    }).then(
      () => null,
      (error: unknown) => error,
    );
    let timer: ReturnType<typeof setTimeout> | undefined;
    const outcome = await Promise.race([
      revocation,
      new Promise<typeof LATE>((resolve) => {
        timer = setTimeout(() => resolve(LATE), BACKEND_LOGOUT_DEADLINE_MS);
      }),
    ]);
    clearTimeout(timer);
    if (outcome === LATE) {
      void revocation.then((error) => error !== null && reportFailure(error));
    } else if (outcome !== null) {
      // A rate limit is the one failure the cookies must survive: the backend
      // never looked at the token, and dropping the browser's only copy would
      // leave it valid until expiry with no way to retry (#1047).
      if (outcome instanceof BackendApiError && outcome.status === 429) {
        return forwardRateLimit(outcome);
      }
      reportFailure(outcome);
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
