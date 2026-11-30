import { type NextRequest } from "next/server";

import {
  BackendApiError,
  backendFetch,
  bffJson,
  bffRefusal,
  forwardedFor,
  forwardRateLimit,
} from "@/lib/server-api";
import { ACCESS_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE, secureCookies } from "@/lib/session-cookie";

interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type?: string;
  /** Where the link was minted to land. Signed into the token, so it cannot
      have been edited between the email and here; still judged again by
      `postSignInDestination` at the landing (#1214). */
  return_to?: string | null;
  /** The link confirmed the account's address and ended what came before it,
      the password among it. */
  password_cleared?: boolean;
}

export async function POST(request: NextRequest) {
  try {
    const body = (await request.json()) as Record<string, unknown>;
    // The session this browser already holds, if any: a link that confirms the
    // account's address keeps its password only beside a session signed in with it.
    const current = request.cookies.get(REFRESH_TOKEN_COOKIE)?.value;
    const data = await backendFetch<TokenResponse>("/api/v1/auth/magic-link/verify", {
      method: "POST",
      headers: { ...forwardedFor(request) },
      body: JSON.stringify({
        token: body.token,
        ...(current ? { current_refresh_token: current } : {}),
      }),
    });

    const user = await backendFetch("/api/v1/auth/me", {
      headers: { Authorization: `Bearer ${data.access_token}` },
    });

    const response = bffJson({
      user,
      access_token: data.access_token,
      return_to: data.return_to ?? null,
      password_cleared: data.password_cleared ?? false,
    });
    response.cookies.set(ACCESS_TOKEN_COOKIE, data.access_token, {
      httpOnly: true,
      secure: secureCookies(request),
      sameSite: "lax",
      maxAge: 60 * 15,
      path: "/",
    });
    response.cookies.set(REFRESH_TOKEN_COOKIE, data.refresh_token, {
      httpOnly: true,
      secure: secureCookies(request),
      sameSite: "lax",
      maxAge: 60 * 60 * 24 * 7,
      path: "/",
    });
    return response;
  } catch (error) {
    if (error instanceof BackendApiError) {
      if (error.status === 429) return forwardRateLimit(error);
      return bffJson({ detail: error.message }, { status: error.status });
    }
    return bffRefusal("INTERNAL_SERVER_ERROR", 500);
  }
}
