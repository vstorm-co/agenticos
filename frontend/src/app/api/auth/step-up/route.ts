import { type NextRequest } from "next/server";

import {
  BackendApiError,
  backendFetch,
  bffJson,
  bffRefusal,
  forwardedFor,
  forwardRateLimit,
} from "@/lib/server-api";
import { ACCESS_TOKEN_COOKIE } from "@/lib/session-cookie";

/**
 * Confirm it's you by typing the password again. The proof is kept on the session
 * the access cookie names, so the cookies stay as they are.
 */
export async function POST(request: NextRequest) {
  const accessToken = request.cookies.get(ACCESS_TOKEN_COOKIE)?.value;
  if (!accessToken) return bffRefusal("NOT_AUTHENTICATED", 401);
  try {
    const body = (await request.json()) as Record<string, unknown>;
    await backendFetch<unknown>("/api/v1/auth/step-up", {
      method: "POST",
      headers: { Authorization: `Bearer ${accessToken}`, ...forwardedFor(request) },
      body: JSON.stringify(body),
    });
    return bffJson({ confirmed: true });
  } catch (error) {
    if (error instanceof BackendApiError) {
      if (error.status === 429) return forwardRateLimit(error);
      // The backend's own body, so a wrong password reaches the field it names.
      return bffJson(error.data, { status: error.status });
    }
    return bffRefusal("INTERNAL_SERVER_ERROR", 500);
  }
}
