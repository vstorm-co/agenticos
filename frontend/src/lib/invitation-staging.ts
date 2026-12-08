/**
 * The client half of the invitation server-side exchange (#1414).
 *
 * An invitee follows `/invitations/<token>` while signed out. Rather than carry the
 * token through the sign-in round trip - in a `returnTo` query, in browser history,
 * in `sessionStorage` - it is handed to the server here, before the redirect to
 * login. The server stores it under an opaque handle and sets that handle as an
 * `httpOnly` cookie no script can read; all that comes back is whether the token
 * named a live invitation. After sign-in the same cookie closes the acceptance.
 */

import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { invitationUnavailable } from "@/lib/invitation-failure";
import { INVITATION_FLOW_PARAM } from "@/lib/invitation-links";
import type { InvitationAccepted, StagedInvitationPreview } from "@/types";

/** What staging a link came to: a flow to sign in with, or why there is none. */
export type StagingOutcome =
  | { status: "staged"; flow: string }
  /** The link was refused - expired, withdrawn, used or never real; trying again cannot help. */
  | { status: "refused" }
  /** No answer about the link arrived; the same link may stage in a moment. */
  | { status: "unavailable" };

/**
 * Exchange an invitation token for the server-set handle cookie.
 *
 * Answers the flow id the exchange minted - what the pending landing carries so the
 * accept can find this staging's cookie among any others - or why there is none.
 * The two reasons lead to different screens: a refused link cannot be retried, and
 * the invitee needs a new one, while a server that was unreachable or rate limited
 * leaves the link as good as it was. They used to be one answer, so an expired link
 * offered "try again" for ever (#3730).
 */
export async function stageInvitation(token: string): Promise<StagingOutcome> {
  try {
    const { flow } = await apiClient.post<{ staged: boolean; flow: string }>("/invitations/stage", {
      token,
    });
    return { status: "staged", flow };
  } catch (error) {
    if (invitationUnavailable(error)) return { status: "unavailable" };
    if (error instanceof ApiError) return { status: "refused" };
    throw error;
  }
}

/**
 * What the flow's staged invitation offers, or `null` when it cannot be read.
 *
 * Only a hint for the sign-in pages - which one opens first, and the organization
 * they name - so a refusal or a failed read answers `null` and the pages fall back
 * to their plain form. The accept after sign-in is what decides.
 */
export async function previewStagedInvitation(
  flow: string,
): Promise<StagedInvitationPreview | null> {
  try {
    return await apiClient.get<StagedInvitationPreview>(
      `/invitations/stage?${INVITATION_FLOW_PARAM}=${encodeURIComponent(flow)}`,
    );
  } catch {
    return null;
  }
}

/**
 * Redeem the flow's staged handle and accept the invitation as the signed-in user.
 *
 * A landing reached with no flow still asks, and is refused as a miss: there is no
 * cookie to redeem, and the card reports it the same way it reports a lapsed one.
 * Every refusal is thrown as it came, for `invitationFailure` to read.
 */
export async function acceptStagedInvitation(flow: string | null): Promise<string> {
  const path = flow
    ? `/invitations/pending/accept?${INVITATION_FLOW_PARAM}=${encodeURIComponent(flow)}`
    : "/invitations/pending/accept";
  const accepted = await apiClient.post<InvitationAccepted>(path);
  return accepted.organization_id;
}
