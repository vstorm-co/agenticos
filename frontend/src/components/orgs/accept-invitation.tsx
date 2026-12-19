"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";

import { useAuth } from "@/hooks";
import { useStagedInvitation } from "@/hooks/use-staged-invitation";
import {
  InvitationAcceptCard,
  InvitationFailureNotice,
  InvitationFrame,
} from "@/components/orgs/invitation-accept-card";
import { Spinner } from "@/components/ui";
import { pendingLandingFor } from "@/lib/invitation-links";
import {
  acceptStagedInvitation,
  stageInvitation,
  type StagingOutcome,
} from "@/lib/invitation-staging";

/**
 * Accepting an invitation link for somebody who was already signed in.
 *
 * Separate from the page so it can be tested: the page's only job is to unwrap
 * `params`, and `use()` on a promise does not settle under the test renderer - so
 * anything asserted through the page passes whether or not the page works.
 *
 * **It navigates nowhere when nobody is signed in.** `AuthGuard`, which wraps every
 * dashboard route, has already exchanged the token for an httpOnly handle and sent
 * that visitor to sign in or up (#1414), so this renders only for someone who was
 * already signed in. This used to push `?redirect=` of its own - a name nothing
 * reads - and because it renders only once the guard has decided, that push
 * replaced the guard's (#1495).
 *
 * It stages the token too, on arrival. That is what lets the card name the
 * organization and the role before the person decides, and what lets somebody
 * signed in as another account sign out and continue: the flow rides the sign-in
 * round trip, never the token (#3730).
 *
 * **It asks before joining**, where the staged landing does not. The person reaching
 * the landing signed in or up after a page naming the organization; this person
 * arrived signed in, by a link anybody could have sent them, and joining them to an
 * organization - and switching their console to it - without a click would let
 * whoever made the link choose where their next conversation goes.
 */
export function AcceptInvitation({ token }: { token: string }) {
  const { isAuthenticated } = useAuth();
  const t = useTranslations("pages.invitations");
  const [staging, setStaging] = useState<StagingOutcome | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!isAuthenticated) return;
    let current = true;
    void stageInvitation(token).then((outcome) => {
      if (current) setStaging(outcome);
    });
    return () => {
      current = false;
    };
  }, [isAuthenticated, token, attempt]);

  const flow = staging?.status === "staged" ? staging.flow : null;
  const invitation = useStagedInvitation(flow ? pendingLandingFor(flow) : null);

  if (!isAuthenticated) return null;

  if (flow) {
    return (
      <InvitationAcceptCard
        flow={flow}
        invitation={invitation}
        accept={() => acceptStagedInvitation(flow)}
      />
    );
  }

  return (
    <InvitationFrame
      presentation="page"
      title={t("teamInvitation")}
      description={t("youAposVeBeen")}
    >
      {staging === null ? (
        <Spinner className="text-muted-foreground h-6 w-6" />
      ) : (
        <InvitationFailureNotice
          failure={{ kind: staging.status === "refused" ? "refused" : "unavailable" }}
          flow={null}
          presentation="page"
          onRetry={() => {
            setStaging(null);
            setAttempt((count) => count + 1);
          }}
        />
      )}
    </InvitationFrame>
  );
}
