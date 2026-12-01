import { unverifiedClaims } from "@/lib/jwt-claims";

/** Unverified token hints used only to invalidate local work, never to grant access. */
export type AccessTokenIdentity = { sid: string | null; sub: string | null };

export function accessTokenIdentity(token: string | null): AccessTokenIdentity {
  const claims = token === null ? null : unverifiedClaims(token);
  return {
    sid: typeof claims?.sid === "string" && claims.sid.length > 0 ? claims.sid : null,
    sub: typeof claims?.sub === "string" && claims.sub.length > 0 ? claims.sub : null,
  };
}
