import { type NextRequest } from "next/server";

import {
  BackendApiError,
  backendFetch,
  bffJson,
  bffRefusal,
  forwardedFor,
  forwardRateLimit,
} from "@/lib/server-api";
import { REFRESH_TOKEN_COOKIE, setSessionCookies } from "@/lib/session-cookie";
import type { MfaChallenge } from "@/lib/mfa-api";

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
    // A link that confirms the account's address keeps its password only beside
    // a session this browser already holds, signed in with that password.
    const current = request.cookies.get(REFRESH_TOKEN_COOKIE)?.value;
    const data = await backendFetch<TokenResponse | MfaChallenge>(
      "/api/v1/auth/magic-link/verify",
      {
        method: "POST",
        headers: { ...forwardedFor(request) },
        body: JSON.stringify({
          token: body.token,
          ...(current ? { current_refresh_token: current } : {}),
        }),
      },
    );

    if ("mfa_required" in data) return bffJson(data);

    const user = await backendFetch("/api/v1/auth/me", {
      headers: { Authorization: `Bearer ${data.access_token}` },
    });

    const response = bffJson({
      user,
      access_token: data.access_token,
      return_to: data.return_to ?? null,
      password_cleared: data.password_cleared ?? false,
    });
    setSessionCookies(request, response, data.access_token, data.refresh_token);
    return response;
  } catch (error) {
    if (error instanceof BackendApiError) {
      if (error.status === 429) return forwardRateLimit(error);
      return bffJson({ detail: error.message }, { status: error.status });
    }
    return bffRefusal("INTERNAL_SERVER_ERROR", 500);
  }
}
