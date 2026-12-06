"use client";

import { useEffect, useRef, useState } from "react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, XCircle, Loader2 } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/hooks/use-auth";
import { ROUTES } from "@/lib/constants";
import { invitationFailure, type InvitationFailure } from "@/lib/invitation-failure";
import { pendingLandingFor } from "@/lib/invitation-links";
import { qk } from "@/lib/query-keys";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import type { StagedInvitationPreview } from "@/types";

type Presentation = "page" | "inline";

type Status =
  { phase: "idle" | "loading" | "joined" } | { phase: "failed"; failure: InvitationFailure };

/**
 * The confirm-and-join card both invitation paths render.
 *
 * Both accept through a staged handle (#1414): the pending landing redeems the one
 * staged before sign-in, and the token page stages its own on arrival, so a person
 * signed in as the wrong account can sign out and continue without the token riding
 * the sign-in round trip. What differs is whether the card asks first - see
 * `automatic`. The wording, the states and where a success or a refusal lands are the
 * same, so they live here once rather than in two components that drift.
 */
export function InvitationAcceptCard({
  accept,
  flow,
  invitation,
  presentation = "page",
  onAccepted,
  automatic = false,
}: {
  accept: () => Promise<string>;
  /** The staged flow being accepted; signing out to switch accounts returns to it. */
  flow: string | null;
  /** What the invitation offers, once read: the card names the organization and role. */
  invitation?: Pick<StagedInvitationPreview, "organization_name" | "role">;
  presentation?: Presentation;
  /** Replaces navigation after the accepted organization becomes active. */
  onAccepted?: (organizationId: string) => void;
  /**
   * Accept on arrival. For the staged landing: the visitor followed the link and
   * signed in or up after a page naming the organization, which is the confirmation.
   * A person who was already signed in is asked instead - a link handed to them must
   * not join them to an organization on its own.
   */
  automatic?: boolean;
}) {
  const t = useTranslations("pages.invitations");
  const invitations = useTranslations("invitations");
  const router = useRouter();
  const queryClient = useQueryClient();
  const setActiveOrgId = useOrgStore((state) => state.setActiveOrgId);
  const [status, setStatus] = useState<Status>({ phase: automatic ? "loading" : "idle" });

  const started = useRef(false);

  const handleAccept = async () => {
    setStatus({ phase: "loading" });
    try {
      const organizationId = await accept();
      // The person accepted an invitation to work there, so that is where the
      // console now is - not still in whichever organization it had selected
      // (#2156). The list is refetched first, so the switcher can name it.
      await queryClient.invalidateQueries({ queryKey: qk.organizations.list() });
      setActiveOrgId(organizationId);
      setStatus({ phase: "joined" });
      if (onAccepted) onAccepted(organizationId);
      else router.push("/onboarding?welcome=1&entry=joined");
    } catch (error) {
      setStatus({ phase: "failed", failure: invitationFailure(error) });
    }
  };

  useEffect(() => {
    // Once per mount: a remount in development must not accept twice.
    if (!automatic || started.current) return;
    started.current = true;
    void handleAccept();
    // handleAccept is recreated every render; the ref, not the deps, bounds this.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [automatic]);

  const organization = invitation?.organization_name;
  const role = invitation
    ? invitations.has(`received.roles.${invitation.role}`)
      ? invitations(`received.roles.${invitation.role}`)
      : invitation.role
    : null;

  return (
    <InvitationFrame
      presentation={presentation}
      title={organization ? invitations("staged.title", { organization }) : t("teamInvitation")}
      description={role ? invitations("received.role", { role }) : t("youAposVeBeen")}
    >
      {status.phase === "joined" && (
        <>
          <CheckCircle2 className="text-foreground h-12 w-12" />
          <p className="text-sm font-medium">{t("youJoinedOrganization")}</p>
        </>
      )}
      {status.phase === "failed" && (
        <InvitationFailureNotice
          failure={status.failure}
          flow={flow}
          organization={organization}
          presentation={presentation}
          onRetry={handleAccept}
        />
      )}
      {automatic && status.phase === "loading" && (
        <div role="status" className="flex flex-col items-center gap-3">
          <Loader2 className="text-primary h-8 w-8 animate-spin" aria-hidden />
          <p className="text-muted-foreground text-sm">
            {organization ? invitations("staged.joining", { organization }) : t("joining")}
          </p>
        </div>
      )}
      {!automatic && (status.phase === "idle" || status.phase === "loading") && (
        <>
          <p className="text-muted-foreground text-sm">{t("clickBelowAcceptInvitation")}</p>
          <Button onClick={handleAccept} disabled={status.phase === "loading"} className="w-full">
            {status.phase === "loading" ? t("joining") : t("acceptInvitation")}
          </Button>
        </>
      )}
    </InvitationFrame>
  );
}

/** The card around every invitation state, centred on a page or fitted inline. */
export function InvitationFrame({
  presentation,
  title,
  description,
  children,
}: {
  presentation: Presentation;
  title: string;
  description: string;
  children: React.ReactNode;
}) {
  const t = useTranslations("pages.invitations");
  return (
    <div
      className={
        presentation === "page" ? "flex min-h-screen items-center justify-center p-4" : "w-full"
      }
    >
      <Card
        className={cn("w-full", presentation === "page" && "max-w-md")}
        role="region"
        aria-label={t("teamInvitation")}
      >
        <CardHeader className={presentation === "page" ? "text-center" : undefined}>
          <CardTitle>{title}</CardTitle>
          <CardDescription>{description}</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col items-center gap-4 text-center">
          {children}
        </CardContent>
      </Card>
    </div>
  );
}

/**
 * Why the invitation was not accepted, and the one way forward that fits.
 *
 * A retry is offered only where the same request can succeed later - no free seat,
 * a server that did not answer, a failure nothing explained. A dead invitation asks
 * for a new link instead: retrying it used to be the only button, and it could never
 * work (#3730).
 */
export function InvitationFailureNotice({
  failure,
  flow,
  organization,
  presentation,
  onRetry,
}: {
  failure: InvitationFailure;
  flow: string | null;
  organization?: string;
  presentation: Presentation;
  onRetry?: () => void;
}) {
  const t = useTranslations("invitations.failure");
  const page = useTranslations("pages.invitations");
  const start = useTranslations("start");
  const router = useRouter();
  const { logout } = useAuth();
  const signedInAs = useAuthStore((state) => state.user?.email ?? "");
  const setActiveOrgId = useOrgStore((state) => state.setActiveOrgId);

  let heading: string;
  let body: string;
  let action: React.ReactNode = null;
  let retry = false;
  switch (failure.kind) {
    case "wrongAccount":
      heading = t("wrongAccountTitle");
      body = failure.invitedEmail
        ? t("wrongAccountEmail", { invited: failure.invitedEmail, current: signedInAs })
        : t("wrongAccountDomain", { domain: failure.emailDomain ?? "", current: signedInAs });
      action = (
        <Button onClick={() => void logout(flow ? pendingLandingFor(flow) : undefined)}>
          {t("signOutAndContinue")}
        </Button>
      );
      break;
    case "alreadyMember": {
      const name = failure.organizationName ?? organization;
      heading = name ? t("alreadyMemberTitle", { organization: name }) : t("alreadyMemberUnnamed");
      body = t("alreadyMemberBody");
      action = (
        <Button
          onClick={() => {
            if (failure.organizationId) setActiveOrgId(failure.organizationId);
            router.push(ROUTES.CHAT);
          }}
        >
          {name ? t("open", { organization: name }) : t("openUnnamed")}
        </Button>
      );
      break;
    }
    case "expired":
    case "revoked":
    case "used":
      heading = t(`${failure.kind}Title`);
      body = t("askForNewLink");
      break;
    case "refused":
      heading = t("refusedTitle");
      body = t("refusedBody");
      break;
    case "lapsed":
      heading = t("lapsedTitle");
      body = t("lapsedBody");
      break;
    case "seatLimit":
      heading = t("seatLimitTitle");
      body = t("seatLimitBody");
      retry = true;
      break;
    case "unavailable":
      heading = t("unavailableTitle");
      body = t("unavailableBody");
      retry = true;
      break;
    case "failed":
      heading = page("failedAcceptInvitation");
      body = t("failedBody");
      retry = true;
      break;
  }
  const offerStart =
    presentation === "page" && failure.kind !== "alreadyMember" && failure.kind !== "wrongAccount";

  return (
    <>
      <XCircle className="text-destructive h-12 w-12" aria-hidden />
      <div role="alert" className="space-y-1">
        <p className="text-sm font-medium">{heading}</p>
        <p className="text-muted-foreground text-xs">{body}</p>
      </div>
      {(action || (retry && onRetry) || offerStart) && (
        <div className="flex flex-wrap justify-center gap-2">
          {action}
          {retry && onRetry && (
            <Button variant="outline" onClick={onRetry}>
              {start("retry")}
            </Button>
          )}
          {offerStart && (
            <Button variant="outline" onClick={() => router.push("/onboarding")}>
              {start("openStart")}
            </Button>
          )}
        </div>
      )}
    </>
  );
}
