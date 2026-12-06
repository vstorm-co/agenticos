import { NextRequest } from "next/server";
import { BackendApiError, backendFetch, bffJson, bffRefusal } from "@/lib/server-api";
import { platformProxy } from "@/lib/platform-proxy";
import { ACCESS_TOKEN_COOKIE } from "@/lib/session-cookie";

export const { DELETE } = platformProxy();

export async function GET(request: NextRequest) {
  try {
    const accessToken = request.cookies.get(ACCESS_TOKEN_COOKIE)?.value;
    if (!accessToken) return bffRefusal("NOT_AUTHENTICATED", 401);
    const data = await backendFetch("/api/v1/users/me", {
      headers: { Authorization: `Bearer ${accessToken}` },
    });
    return bffJson(data);
  } catch (error) {
    if (error instanceof BackendApiError)
      return bffJson({ detail: error.message }, { status: error.status });
    return bffRefusal("INTERNAL_SERVER_ERROR", 500);
  }
}

export async function PATCH(request: NextRequest) {
  try {
    const accessToken = request.cookies.get(ACCESS_TOKEN_COOKIE)?.value;
    if (!accessToken) return bffRefusal("NOT_AUTHENTICATED", 401);
    const body = await request.json();
    const data = await backendFetch("/api/v1/users/me", {
      method: "PATCH",
      headers: { Authorization: `Bearer ${accessToken}`, "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    return bffJson(data);
  } catch (error) {
    // The backend's own body: a new address can be refused until the person
    // confirms it is them, and the console needs the code that says so.
    if (error instanceof BackendApiError)
      return bffJson(error.data ?? { detail: error.message }, { status: error.status });
    return bffRefusal("INTERNAL_SERVER_ERROR", 500);
  }
}
