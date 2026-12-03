"use client";

import { useQuery } from "@tanstack/react-query";

import { invitationFlowFrom } from "@/lib/invitation-links";
import { previewStagedInvitation } from "@/lib/invitation-staging";
import { qk } from "@/lib/query-keys";

/**
 * The staged invitation a sign-in page's `returnTo` is bound to, if any.
 *
 * Only a `returnTo` naming the pending landing of a flow is read; anything else, or a
 * preview the server would not give, answers `undefined` and the page shows its plain
 * form. The handle stays in its cookie, so reading this spends nothing.
 */
export function useStagedInvitation(returnTo: string | null) {
  const flow = invitationFlowFrom(returnTo);
  const query = useQuery({
    queryKey: qk.invitations.staged(flow ?? ""),
    queryFn: () => previewStagedInvitation(flow as string),
    enabled: flow !== null,
    staleTime: Infinity,
    retry: false,
  });
  return flow === null ? undefined : (query.data ?? undefined);
}
