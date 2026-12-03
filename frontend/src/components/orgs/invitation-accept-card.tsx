"use client";

import { useEffect, useRef, useState } from "react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, XCircle, Loader2 } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { qk } from "@/lib/query-keys";
import { cn } from "@/lib/utils";
import { useOrgStore } from "@/stores/org-store";

/**
 * The confirm-and-join card both invitation paths render.
 *
 * What differs between them is the accept call handed in: the direct token page
 * calls the token accept, the staged pending page (#1414) redeems its httpOnly
 * cookie. The wording, the four states and where a success or a refusal lands are
 * the same, so they live here once rather than in two components that drift.
 */
export function InvitationAcceptCard({
  accept,
  presentation = "page",
  onAccepted,
  automatic = false,
  organizationName,
}: {
  accept: () => Promise<string>;
  presentation?: "page" | "inline";
  /** Replaces navigation after the accepted organization becomes active. */
  onAccepted?: (organizationId: string) => void;
  /**
   * Accept on arrival. For the staged landing: the visitor followed the link and
   * signed in or up to join, so a second confirmation only delays them. A refusal
   * still shows, with a retry.
   */
  automatic?: boolean;
  /** Named in the title when known, so the card says where the visitor is joining. */
  organizationName?: string;
}) {
  const t = useTranslations("pages.invitations");
  const start = useTranslations("start");
  const staged = useTranslations("invitations.staged");
  const router = useRouter();
  const queryClient = useQueryClient();
  const setActiveOrgId = useOrgStore((state) => state.setActiveOrgId);
  const [status, setStatus] = useState<"idle" | "loading" | "success" | "error">("idle");

  const started = useRef(false);

  const handleAccept = async () => {
    setStatus("loading");
    try {
      const organizationId = await accept();
      // The person accepted an invitation to work there, so that is where the
      // console now is - not still in whichever organization it had selected
      // (#2156). The list is refetched first, so the switcher can name it.
      await queryClient.invalidateQueries({ queryKey: qk.organizations.list() });
      setActiveOrgId(organizationId);
      setStatus("success");
      if (onAccepted) onAccepted(organizationId);
      else router.push("/onboarding?welcome=1&entry=joined");
    } catch {
      setStatus("error");
    }
  };

  useEffect(() => {
    // Once per mount: a remount in development must not redeem a spent handle again.
    if (!automatic || started.current) return;
    started.current = true;
    void handleAccept();
    // handleAccept is recreated every render; the ref, not the deps, bounds this.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [automatic]);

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
          <CardTitle>
            {organizationName
              ? staged("title", { organization: organizationName })
              : t("teamInvitation")}
          </CardTitle>
          <CardDescription>{t("youAposVeBeen")}</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col items-center gap-4">
          {status === "success" && (
            <>
              <CheckCircle2 className="text-foreground h-12 w-12" />
              <p className="text-sm font-medium">{t("youJoinedOrganization")}</p>
              <p className="text-muted-foreground text-xs">{t("redirectingYourOrganizations")}</p>
            </>
          )}
          {status === "error" && (
            <>
              <XCircle className="text-destructive h-12 w-12" />
              <p className="text-sm font-medium">{t("failedAcceptInvitation")}</p>
              <p className="text-muted-foreground text-xs">{start("invitationFailure")}</p>
              <Button variant="outline" onClick={handleAccept}>
                {start("retry")}
              </Button>
              {presentation === "page" && (
                <Button variant="outline" onClick={() => router.push("/onboarding")}>
                  {start("openStart")}
                </Button>
              )}
            </>
          )}
          {(status === "idle" || status === "loading") && (
            <>
              {status === "loading" && <Loader2 className="text-primary h-8 w-8 animate-spin" />}
              <p className="text-muted-foreground text-sm">{t("clickBelowAcceptInvitation")}</p>
              <Button onClick={handleAccept} disabled={status === "loading"} className="w-full">
                {status === "loading" ? t("joining") : t("acceptInvitation")}
              </Button>
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
