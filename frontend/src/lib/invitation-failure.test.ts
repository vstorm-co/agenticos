import { describe, expect, it } from "vitest";

import { ApiError } from "./api-error";
import { invitationFailure, invitationUnavailable } from "./invitation-failure";

/** A refusal in the backend's envelope, as the accept route passes it through. */
function refusal(status: number, code: string, details: Record<string, unknown> | null = null) {
  return new ApiError(status, "refused", { error: { code, message: "refused", details } });
}

describe("reading why an invitation was not accepted", () => {
  it("names the invited address when another account is signed in", () => {
    const failure = invitationFailure(
      refusal(403, "INVITATION_WRONG_ACCOUNT", { invited_email: "i***@acme.test" }),
    );

    expect(failure).toEqual({
      kind: "wrongAccount",
      invitedEmail: "i***@acme.test",
      emailDomain: null,
    });
  });

  it("names the domain a link is limited to", () => {
    const failure = invitationFailure(
      refusal(403, "INVITATION_WRONG_ACCOUNT", { email_domain: "acme.test" }),
    );

    expect(failure).toEqual({ kind: "wrongAccount", invitedEmail: null, emailDomain: "acme.test" });
  });

  it("points a member at the organization they are already in", () => {
    const failure = invitationFailure(
      refusal(409, "INVITATION_ALREADY_MEMBER", {
        organization_id: "org-acme",
        organization_name: "Acme",
      }),
    );

    expect(failure).toEqual({
      kind: "alreadyMember",
      organizationId: "org-acme",
      organizationName: "Acme",
    });
  });

  it("reads a refusal with no details as naming nothing, not as a crash", () => {
    // An organization deleted since: the backend names no organization.
    expect(invitationFailure(refusal(409, "INVITATION_ALREADY_MEMBER"))).toEqual({
      kind: "alreadyMember",
      organizationId: null,
      organizationName: null,
    });
  });

  it.each([
    ["INVITATION_EXPIRED", "expired"],
    ["INVITATION_REVOKED", "revoked"],
    ["INVITATION_ALREADY_USED", "used"],
    ["INVITATION_USED_UP", "used"],
  ])("reads %s as %s", (code, kind) => {
    expect(invitationFailure(refusal(400, code))).toEqual({ kind });
  });

  it("reads a full organization from the status, whatever it is called", () => {
    expect(invitationFailure(refusal(402, "PAYMENT_REQUIRED"))).toEqual({ kind: "seatLimit" });
  });

  it("reads a miss as a lapsed staging, from the backend or from the route's own refusal", () => {
    expect(invitationFailure(refusal(404, "NOT_FOUND"))).toEqual({ kind: "lapsed" });
    expect(invitationFailure(new ApiError(404, "x", { code: "INVITATION_NOT_FOUND" }))).toEqual({
      kind: "lapsed",
    });
  });

  it("calls a server that did not answer unavailable, since the invitation is untouched", () => {
    expect(invitationFailure(new ApiError(502, "bad gateway"))).toEqual({ kind: "unavailable" });
    expect(invitationFailure(new TypeError("Failed to fetch"))).toEqual({ kind: "unavailable" });
  });

  it("leaves anything else a plain failure rather than guessing a reason", () => {
    expect(invitationFailure(refusal(403, "AUTHORIZATION_ERROR"))).toEqual({ kind: "failed" });
    expect(invitationFailure(new Error("odd"))).toEqual({ kind: "failed" });
  });
});

describe("telling an unavailable server from an answer", () => {
  it.each([
    ["a rate limit", new ApiError(429, "x"), true],
    ["a request timeout", new ApiError(408, "x"), true],
    ["a server fault", new ApiError(500, "x"), true],
    ["no response", new TypeError("Failed to fetch"), true],
    ["its own deadline", new DOMException("t", "TimeoutError"), true],
    ["a refusal", new ApiError(404, "x"), false],
    ["an unrelated error", new Error("x"), false],
  ])("%s", (_, error, unavailable) => {
    expect(invitationUnavailable(error)).toBe(unavailable);
  });
});
