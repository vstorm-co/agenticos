import type { NextRequest } from "next/server";
import { BackendApiError, backendFetch, bffJson, bffRefusal, forwardedFor } from "@/lib/server-api";
import { INVITATION_FLOW_PARAM, isInvitationFlow, stageCookieName } from "@/lib/invitation-links";
import { ACCESS_TOKEN_COOKIE } from "@/lib/session-cookie";

/**
 * Close a staged invitation once the invitee has signed in (#1414).
 *
 * The pending landing names its flow in `?flow=`, and the handle rides the `httpOnly`
 * cookie of that name, which this route reads and the browser cannot. It is forwarded
 * to the backend in a header, redeemed there once the invitation is accepted as the
 * caller - with the caller's own address forwarded, since the backend rate
 * limits this per IP and would otherwise count every invitee against the frontend
 * container.
 *
 * The backend's refusal is passed through whole, code and details included: the card
 * answers a wrong account, a full organization and a membership the person already
 * holds with different ways forward, and a bare message would leave it one generic
 * failure.
 *
 * The backend spends the handle only on a successful acceptance (#3730), so the cookie
 * goes with it then. On a refusal it is cleared only where nothing it names can be
 * accepted from this browser any more: a dead invitation (400), a handle the server no
 * longer holds (404), a membership the person already has (409). It is kept wherever
 * the same flow can still finish - another account signing in after a wrong-account
 * 403, a seat freeing up after a 402, a retry after a 429, a 5xx or an unreachable
 * backend - because a retry answering a miss is cheaper than an invitation lost.
 */
function nothingLeftToAccept(status: number): boolean {
  return status === 400 || status === 404 || status === 409;
}

export async function POST(request: NextRequest) {
  const accessToken = request.cookies.get(ACCESS_TOKEN_COOKIE)?.value;
  if (!accessToken) return bffRefusal("NOT_AUTHENTICATED", 401);

  const flow = request.nextUrl.searchParams.get(INVITATION_FLOW_PARAM);
  if (!isInvitationFlow(flow)) return bffRefusal("INVITATION_NOT_FOUND", 404);
  const cookieName = stageCookieName(flow);
  const handle = request.cookies.get(cookieName)?.value;
  if (!handle) return bffRefusal("INVITATION_NOT_FOUND", 404);

  try {
    const accepted = await backendFetch("/api/v1/invitations/staged/accept", {
      method: "POST",
      headers: {
        ...forwardedFor(request),
        Authorization: `Bearer ${accessToken}`,
        "X-Invitation-Handle": handle,
      },
    });
    const response = bffJson(accepted);
    response.cookies.delete(cookieName);
    return response;
  } catch (error) {
    if (error instanceof BackendApiError) {
      const response = bffJson(error.data ?? { detail: error.message }, { status: error.status });
      if (nothingLeftToAccept(error.status)) response.cookies.delete(cookieName);
      return response;
    }
    return bffRefusal("INTERNAL_SERVER_ERROR", 500);
  }
}
