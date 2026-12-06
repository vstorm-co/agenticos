import { NextRequest, NextResponse } from "next/server";
import {
  BackendApiError,
  backendFetch,
  bffJson,
  bffRefusal,
  forwardedFor,
  forwardRateLimit,
  refusedForConfirmation,
} from "@/lib/server-api";
import { ACCESS_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE, secureCookies } from "@/lib/session-cookie";
import type { User } from "@/types";

const ACCESS_MAXAGE = 60 * 15; // 15 min
const REFRESH_MAXAGE = 60 * 60 * 24 * 7; // 7 days

const cookieOpts = (request: NextRequest, maxAge: number) =>
  ({
    httpOnly: true,
    secure: secureCookies(request),
    sameSite: "lax" as const,
    maxAge,
    path: "/",
  }) as const;

function fetchMe(token: string, request: NextRequest) {
  return backendFetch<User>("/api/v1/auth/me", {
    headers: { Authorization: `Bearer ${token}`, ...forwardedFor(request) },
  });
}

/**
 * Returns the current user AND echoes the access token so the client can use it
 * for WebSocket auth (Sec-WebSocket-Protocol). The access cookie is short-lived
 * (15 min); when it has expired we transparently refresh it using the 7-day
 * refresh cookie so the session - and the chat socket - stay alive across
 * reloads without forcing a re-login.
 */
export async function GET(request: NextRequest) {
  const accessToken = request.cookies.get(ACCESS_TOKEN_COOKIE)?.value;
  const refreshToken = request.cookies.get(REFRESH_TOKEN_COOKIE)?.value;

  if (accessToken) {
    try {
      const data = await fetchMe(accessToken, request);
      return bffJson({ ...data, access_token: accessToken });
    } catch (error) {
      if (error instanceof BackendApiError && error.status === 429) {
        return forwardRateLimit(error);
      }
      if (refusedForConfirmation(error)) return bffRefusal("EMAIL_CONFIRMATION_REQUIRED", 403);
      if (!(error instanceof BackendApiError) || error.status !== 401) {
        const status = error instanceof BackendApiError ? error.status : 500;
        return bffRefusal("FAILED_TO_GET_USER", status);
      }
      // 401 → fall through and try to refresh.
    }
  }

  if (!refreshToken) {
    return bffRefusal("NOT_AUTHENTICATED", 401);
  }

  let refreshed: { access_token: string; refresh_token?: string };
  try {
    refreshed = await backendFetch<{ access_token: string; refresh_token?: string }>(
      "/api/v1/auth/refresh",
      {
        method: "POST",
        headers: { ...forwardedFor(request) },
        body: JSON.stringify({ refresh_token: refreshToken }),
      },
    );
  } catch (error) {
    // A rate limit is a wait, not an expired session. This is the refresh
    // nobody asked for - every page load makes it once the 15-minute access
    // cookie is out - so treating its 429 as "logged out" is what signs a whole
    // office out at once when they share an address (#1047).
    if (error instanceof BackendApiError && error.status === 429) {
      return forwardRateLimit(error);
    }
    if (refusedForConfirmation(error)) return bffRefusal("EMAIL_CONFIRMATION_REQUIRED", 403);
    // Only a refusal of the token ends the session. An unreachable backend, or a
    // 502 while it redeploys, may even have rotated the token before the answer
    // was lost - the backend's reuse grace accepts the cookie still held here,
    // so clearing it would be what signs the person out.
    if (!(error instanceof BackendApiError) || error.status !== 401) {
      const status = error instanceof BackendApiError ? error.status : 500;
      return bffRefusal("FAILED_TO_GET_USER", status);
    }
    const response = bffRefusal("NOT_AUTHENTICATED", 401);
    response.cookies.set(ACCESS_TOKEN_COOKIE, "", cookieOpts(request, 0));
    response.cookies.set(REFRESH_TOKEN_COOKIE, "", cookieOpts(request, 0));
    return response;
  }

  // The refresh has rotated the token, so the new cookies go out whatever the
  // read below answers: dropping them would leave the browser holding the one the
  // backend just spent.
  let response: NextResponse;
  try {
    const data = await fetchMe(refreshed.access_token, request);
    response = bffJson({ ...data, access_token: refreshed.access_token });
  } catch (error) {
    if (error instanceof BackendApiError && error.status === 429) {
      response = forwardRateLimit(error);
    } else {
      const status = error instanceof BackendApiError ? error.status : 500;
      response = bffRefusal("FAILED_TO_GET_USER", status);
    }
  }
  response.cookies.set(
    ACCESS_TOKEN_COOKIE,
    refreshed.access_token,
    cookieOpts(request, ACCESS_MAXAGE),
  );
  if (refreshed.refresh_token) {
    response.cookies.set(
      REFRESH_TOKEN_COOKIE,
      refreshed.refresh_token,
      cookieOpts(request, REFRESH_MAXAGE),
    );
  }
  return response;
}
