import type { NextRequest } from "next/server";

import {
  BackendApiError,
  backendFetch,
  bffJson,
  bffRefusal,
  forwardedFor,
  forwardRateLimit,
} from "@/lib/server-api";
import { ACCESS_TOKEN_COOKIE, setSessionCookies } from "@/lib/session-cookie";

type Context = { params: Promise<{ action?: string[] }> };

function authenticated(request: NextRequest): Record<string, string> {
  const token = request.cookies.get(ACCESS_TOKEN_COOKIE)?.value;
  return token ? { Authorization: `Bearer ${token}` } : {};
}

function failure(error: unknown) {
  if (error instanceof BackendApiError) {
    if (error.status === 429) return forwardRateLimit(error);
    return bffJson(error.data, { status: error.status });
  }
  return bffRefusal("INTERNAL_SERVER_ERROR", 500);
}

export async function GET(request: NextRequest, context: Context) {
  if ((await context.params).action?.length) return bffJson(null, { status: 404 });
  try {
    return bffJson(await backendFetch("/api/v1/auth/mfa", { headers: authenticated(request) }));
  } catch (error) {
    return failure(error);
  }
}

const paths: Readonly<Partial<Record<string, string>>> = {
  verify: "/api/v1/auth/mfa/verify",
  "totp/enroll": "/api/v1/auth/mfa/totp/enroll",
  "totp/confirm": "/api/v1/auth/mfa/totp/confirm",
  "totp/disable": "/api/v1/auth/mfa/totp/disable",
};

export async function POST(request: NextRequest, context: Context) {
  const action = (await context.params).action?.join("/") ?? "";
  const path = Object.hasOwn(paths, action) ? paths[action] : undefined;
  if (!path) return bffJson(null, { status: 404 });

  // Forms cannot send JSON, and the BFF does not grant cross-origin preflights.
  const site = request.headers.get("sec-fetch-site");
  const contentType = request.headers.get("content-type")?.split(";", 1)[0]?.trim().toLowerCase();
  if (
    contentType !== "application/json" ||
    (site !== null && site !== "same-origin" && site !== "none")
  ) {
    return bffRefusal("FORBIDDEN", 403);
  }

  try {
    const data = await backendFetch<
      | { provisioning_uri: string; manual_key: string; enrollment: string }
      | {
          access_token: string;
          refresh_token: string;
          return_to?: string;
          recovery_codes?: string[];
        }
    >(path, {
      method: "POST",
      headers: {
        ...(action === "verify" ? {} : authenticated(request)),
        ...forwardedFor(request),
      },
      body: JSON.stringify(await request.json()),
    });

    if ("provisioning_uri" in data) return bffJson(data);
    const { refresh_token, ...result } = data;
    const response = bffJson(
      action === "verify"
        ? {
            ...result,
            user: await backendFetch("/api/v1/auth/me", {
              headers: { Authorization: `Bearer ${data.access_token}` },
            }),
          }
        : result,
    );
    setSessionCookies(request, response, data.access_token, refresh_token);
    return response;
  } catch (error) {
    return failure(error);
  }
}
