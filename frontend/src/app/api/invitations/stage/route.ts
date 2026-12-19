import { NextRequest } from "next/server";
import { BackendApiError, backendFetch, bffJson, bffRefusal, forwardedFor } from "@/lib/server-api";
import { INVITATION_FLOW_PARAM, isInvitationFlow, stageCookieName } from "@/lib/invitation-links";
import { secureCookies } from "@/lib/session-cookie";
import type { StagedInvitationPreview } from "@/types";

/**
 * Stage an invitation deep link before the sign-in round trip (#1414).
 *
 * The token arrives from the browser once, here, and never leaves: the backend
 * stores it under an opaque handle, which this route sets as an `httpOnly` cookie
 * the browser cannot read. The reply carries the flow id and nothing else, so the
 * raw token is not in a response a script sees, in the URL, or in `sessionStorage`.
 * The cookie only has to outlast the handle it names, and the handle's lifetime is
 * the backend's: thirty minutes from the last time anything read it, renewed by every
 * preview, so a sign-up form left open keeps its invitation (#3730). The cookie is
 * therefore an outer bound rather than a copy of that window - a copy expired after
 * thirty minutes from staging however recently the handle was used. Past the handle's
 * end the cookie names nothing, and the accept reports a lapsed invitation.
 *
 * The cookie is named for the flow rather than fixed, because a fixed name is one
 * slot: two invitation links opened side by side while signed out each staged into
 * it, the second overwriting the first, and both pending tabs then redeemed the
 * second. Each staging mints its own id, the pending landing carries it, and the
 * accept reads exactly the cookie that id names.
 */
const STAGE_COOKIE_MAX_AGE_SECONDS = 24 * 60 * 60;

export async function POST(request: NextRequest) {
  try {
    const body = await request.json();
    const { handle } = await backendFetch<{ handle: string }>("/api/v1/invitations/stage", {
      method: "POST",
      headers: { ...forwardedFor(request) },
      body: JSON.stringify({ token: body?.token }),
    });

    const flow = crypto.randomUUID().replaceAll("-", "");
    const response = bffJson({ staged: true, flow });
    response.cookies.set(stageCookieName(flow), handle, {
      httpOnly: true,
      secure: secureCookies(request),
      sameSite: "lax",
      maxAge: STAGE_COOKIE_MAX_AGE_SECONDS,
      path: "/",
    });
    return response;
  } catch (error) {
    if (error instanceof BackendApiError)
      return bffJson({ detail: error.message }, { status: error.status });
    return bffRefusal("INTERNAL_SERVER_ERROR", 500);
  }
}

/**
 * What the flow's staged invitation offers: the organization, the role, the address
 * it was sent to and whether that address already has an account.
 *
 * The sign-in and sign-up pages read it to name the organization and to send an
 * invitee with no account to sign-up first. The handle stays in its `httpOnly`
 * cookie and is only peeked, so the accept after sign-in still redeems it.
 */
export async function GET(request: NextRequest) {
  const flow = request.nextUrl.searchParams.get(INVITATION_FLOW_PARAM);
  if (!isInvitationFlow(flow)) return bffRefusal("INVITATION_NOT_FOUND", 404);
  const handle = request.cookies.get(stageCookieName(flow))?.value;
  if (!handle) return bffRefusal("INVITATION_NOT_FOUND", 404);
  try {
    const preview = await backendFetch<StagedInvitationPreview>("/api/v1/invitations/staged", {
      headers: { ...forwardedFor(request), "X-Invitation-Handle": handle },
    });
    return bffJson(preview);
  } catch (error) {
    if (error instanceof BackendApiError)
      return bffJson({ detail: error.message }, { status: error.status });
    return bffRefusal("INTERNAL_SERVER_ERROR", 500);
  }
}
