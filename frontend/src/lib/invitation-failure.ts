/**
 * Why an invitation could not be staged or accepted, read off the refusal once.
 *
 * The accept used to report every refusal with one sentence listing five possible
 * causes, and the staging before sign-in could not tell a dead link from a server
 * that was briefly away: an invitee holding an expired link was told to try again,
 * and one signed in as the wrong account was signed out by a 401 (#3730). The
 * backend now names each refusal with a stable code, and this module turns the
 * code - or, for the staging, which is public and names nothing, the status - into
 * the one thing the invitee can do next.
 */

import { ApiError, isTimeout } from "@/lib/api-error";

/** A failure that carries nothing beyond its kind. */
type PlainFailureKind =
  | "expired"
  | "revoked"
  | "used"
  /** The staged handle is gone: the link has to be opened again. */
  | "lapsed"
  /** Staging refused the link; the public endpoint does not say why. */
  | "refused"
  | "seatLimit"
  | "unavailable"
  | "failed";

export type InvitationFailure =
  /** Signed in as an account the invitation does not admit; another account may be. */
  | { kind: "wrongAccount"; invitedEmail: string | null; emailDomain: string | null }
  /** Already a member of the organization the invitation is for: the way on is to open it. */
  | { kind: "alreadyMember"; organizationId: string | null; organizationName: string | null }
  | { kind: PlainFailureKind };

const BY_CODE: Readonly<Record<string, PlainFailureKind>> = {
  INVITATION_EXPIRED: "expired",
  INVITATION_REVOKED: "revoked",
  INVITATION_ALREADY_USED: "used",
  INVITATION_USED_UP: "used",
};

function text(value: unknown): string | null {
  return typeof value === "string" && value.length > 0 ? value : null;
}

/**
 * Whether the request failed before any answer about the invitation arrived: no
 * response, a timeout, a rate limit or a server fault. The invitation is as it was,
 * and the same request may succeed in a moment.
 */
export function invitationUnavailable(error: unknown): boolean {
  // A TypeError is what `fetch` rejects with when no response arrived at all.
  if (error instanceof TypeError || isTimeout(error)) return true;
  return (
    error instanceof ApiError &&
    (error.status === 408 || error.status === 429 || error.status >= 500)
  );
}

/** What a failed acceptance means for the invitee. */
export function invitationFailure(error: unknown): InvitationFailure {
  if (invitationUnavailable(error)) return { kind: "unavailable" };
  if (!(error instanceof ApiError)) return { kind: "failed" };
  const details = error.details ?? {};
  if (error.code === "INVITATION_WRONG_ACCOUNT") {
    return {
      kind: "wrongAccount",
      invitedEmail: text(details.invited_email),
      emailDomain: text(details.email_domain),
    };
  }
  if (error.code === "INVITATION_ALREADY_MEMBER") {
    return {
      kind: "alreadyMember",
      organizationId: text(details.organization_id),
      organizationName: text(details.organization_name),
    };
  }
  const named = BY_CODE[error.code];
  if (named) return { kind: named };
  if (error.status === 402) return { kind: "seatLimit" };
  if (error.status === 404) return { kind: "lapsed" };
  return { kind: "failed" };
}
