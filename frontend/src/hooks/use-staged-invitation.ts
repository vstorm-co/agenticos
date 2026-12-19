"use client";

import { useQuery } from "@tanstack/react-query";

import { invitationFlowFrom } from "@/lib/invitation-links";
import { previewStagedInvitation } from "@/lib/invitation-staging";
import { qk } from "@/lib/query-keys";

/** Well inside the handle's thirty-minute window, so one missed read does not lose it. */
export const STAGED_INVITATION_KEEPALIVE_MS = 10 * 60 * 1000;

/**
 * The staged invitation a sign-in page's `returnTo` is bound to, if any.
 *
 * Only a `returnTo` naming the pending landing of a flow is read; anything else, or a
 * preview the server would not give, answers `undefined` and the page shows its plain
 * form. The handle stays in its cookie, so reading this spends nothing.
 *
 * It is read again every few minutes while the page is open. Each read renews the
 * handle's thirty-minute window server-side (#3730), so an invitee who takes their
 * time over the sign-up form still has the invitation when they submit; the window
 * used to run from the staging, and a slow sign-up arrived to a lapsed handle.
 */
export function useStagedInvitation(returnTo: string | null) {
  const flow = invitationFlowFrom(returnTo);
  const query = useQuery({
    queryKey: qk.invitations.staged(flow ?? ""),
    queryFn: () => previewStagedInvitation(flow as string),
    enabled: flow !== null,
    staleTime: Infinity,
    refetchInterval: STAGED_INVITATION_KEEPALIVE_MS,
    refetchIntervalInBackground: true,
    retry: false,
  });
  return flow === null ? undefined : (query.data ?? undefined);
}
