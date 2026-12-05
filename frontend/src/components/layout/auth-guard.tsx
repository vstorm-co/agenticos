"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { SessionChangedError } from "@/lib/api-error";
import { useAuthStore } from "@/stores";
import { readSession, sessionUnavailable, stayOffline, useAdoptSession } from "@/hooks/use-auth";
import { ROUTES } from "@/lib/constants";
import { isSignInPage } from "@/lib/auth-landing";
import { CONFIRMATION_REASON, confirmationRequired } from "@/lib/email-confirmation";
import { invitationTokenFrom, pendingLandingFor } from "@/lib/invitation-links";
import { previewStagedInvitation, stageInvitation } from "@/lib/invitation-staging";
import { useBranding } from "@/components/branding/branding-provider";
import type { User } from "@/types";
import { MfaSetupGate } from "@/components/layout/mfa-policy-gate";
import { ErrorState } from "@/components/states";
import { Spinner } from "@/components/ui";
import { useTranslations } from "next-intl";

export function AuthGuard({ children }: { children: React.ReactNode }) {
  const t = useTranslations("layout");
  const auth = useTranslations("auth");
  const invitationFailure = useTranslations("invitations.failure");
  const router = useRouter();
  const signupOpen = useBranding().signupMode !== "closed";
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated);
  const user = useAuthStore((state) => state.user);
  // Through the same door as every other sign-in. This guard wraps the whole
  // dashboard and re-reads `/auth/me` whenever it finds nobody signed in, so
  // after the first auth check it is the only thing in the tab that can learn
  // the identity has changed - and it used to write the answer straight into
  // the store, leaving the previous account's cache under the new one.
  const adoptSession = useAdoptSession();
  const [checking, setChecking] = useState(!isAuthenticated);
  const [unavailable, setUnavailable] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [offlineAccepted, setOfflineAccepted] = useState(false);
  const [needsProof, setNeedsProof] = useState(false);
  const currentCheck = useRef<{ active: boolean } | null>(null);
  // The invitation token whose staging failed, kept so the retry has it. The URL
  // still carries it too: the guard does not leave the link until the exchange has
  // succeeded, because the token is the only credential the invitee holds.
  const [unstagedToken, setUnstagedToken] = useState<string | null>(null);
  // A link the server refused - expired, withdrawn, used. Nothing on this side can
  // stage it, so the page asks for a new one instead of offering a retry (#3730).
  const [refusedLink, setRefusedLink] = useState(false);

  // Exchange the token for an httpOnly-cookie handle before the sign-in detour, so
  // it never rides `returnTo`, browser history or `sessionStorage` (#1414). The
  // landing carries only the flow id. A link the server refused is said to be dead
  // here, with sign-in offered for someone who already joined; a server that did not
  // answer - unreachable, or rate limiting - keeps the invitee here to try again
  // rather than sending them to sign in with nothing staged to come back to.
  //
  // Most invitees have no account yet, so the form they need first is sign-up: only
  // an address the invitation names and an account already holds opens sign-in. A
  // preview that cannot be read falls back to sign-in, which links to sign-up.
  const stageAndGo = useCallback(
    async (token: string) => {
      const staging = await stageInvitation(token);
      if (staging.status === "staged") {
        const preview = await previewStagedInvitation(staging.flow);
        const firstForm =
          preview && preview.account_exists !== true && signupOpen ? ROUTES.REGISTER : ROUTES.LOGIN;
        setUnstagedToken(null);
        router.replace(
          `${firstForm}?returnTo=${encodeURIComponent(pendingLandingFor(staging.flow))}`,
        );
      } else if (staging.status === "refused") {
        setUnstagedToken(null);
        setRefusedLink(true);
      } else {
        setUnstagedToken(token);
      }
    },
    [router, signupOpen],
  );

  const signInAgain = useCallback(
    async (unconfirmed = false) => {
      const { pathname, search, hash } = window.location;
      const invitationToken = invitationTokenFrom(pathname);
      if (invitationToken) {
        await stageAndGo(invitationToken);
        return;
      }
      // Already on a sign-in page - the login page a sign-out just opened - there
      // is nowhere to come back to: a returnTo of the login page itself sent the
      // next sign-in back to the form.
      const params = [
        ...(isSignInPage(pathname)
          ? []
          : [`returnTo=${encodeURIComponent(pathname + search + hash)}`]),
        ...(unconfirmed ? [`reason=${CONFIRMATION_REASON}`] : []),
      ];
      router.replace(params.length > 0 ? `${ROUTES.LOGIN}?${params.join("&")}` : ROUTES.LOGIN);
    },
    [router, stageAndGo],
  );

  useEffect(
    () => () => {
      if (currentCheck.current) currentCheck.current.active = false;
    },
    [],
  );

  useEffect(() => {
    if (isAuthenticated && attempt === 0) return;
    if (currentCheck.current) currentCheck.current.active = false;
    const check = { active: true };
    currentCheck.current = check;

    const verify = async () => {
      try {
        let answer: Awaited<ReturnType<typeof readSession>>;
        try {
          answer = await readSession();
        } catch (error) {
          if (!check.active) return;
          if (!(error instanceof SessionChangedError)) throw error;
          setNeedsProof(true);
          setChecking(true);
          // One authoritative recheck, never an inference from hydrated state.
          answer = await readSession();
        }
        if (!check.active) return;
        const { access_token, ...user } = answer;
        adoptSession(user as User, access_token ?? null);
        setNeedsProof(false);
        setAttempt(0);
      } catch (error) {
        if (!check.active) return;
        if (error instanceof SessionChangedError) {
          setNeedsProof(true);
          setUnavailable(true);
          return;
        }
        // The apps keep their own cached account readable without a network.
        if (stayOffline(error)) {
          setOfflineAccepted(true);
          return;
        }
        if (sessionUnavailable(error)) {
          setUnavailable(true);
          return;
        }
        await signInAgain(confirmationRequired(error));
      } finally {
        if (check.active) setChecking(false);
      }
    };

    // isAuthenticated may change from hydration or another observer while this
    // check is pending. Only a new check or unmount invalidates this scope.
    void verify();
  }, [isAuthenticated, adoptSession, signInAgain, attempt]);

  const retryStaging = async (token: string) => {
    setChecking(true);
    try {
      await stageAndGo(token);
    } finally {
      setChecking(false);
    }
  };

  const hasOfflineView = offlineAccepted && user !== null;
  if (
    (!isAuthenticated && !hasOfflineView && !unavailable && !unstagedToken && !refusedLink) ||
    (checking && needsProof)
  ) {
    return (
      <div className="flex h-dvh items-center justify-center" role="status" aria-live="polite">
        <Spinner className="text-muted-foreground h-6 w-6" />
        <span className="sr-only">{t("checkingAuthentication")}</span>
      </div>
    );
  }

  if ((unavailable && !isAuthenticated) || needsProof) {
    return (
      <div className="flex min-h-dvh items-center justify-center p-4">
        <ErrorState
          className="w-full max-w-md"
          title={t("sessionUnavailable")}
          description={t("sessionUnavailableHint")}
          secondaryCta={{ label: t("signInAgain"), onClick: () => void signInAgain() }}
          cta={{
            label: t("retrySession"),
            onClick: () => {
              setUnavailable(false);
              setChecking(true);
              setAttempt((current) => current + 1);
            },
          }}
        />
      </div>
    );
  }

  if (refusedLink && !isAuthenticated) {
    return (
      <div className="flex min-h-dvh items-center justify-center p-4">
        <ErrorState
          className="w-full max-w-md"
          title={invitationFailure("refusedTitle")}
          description={invitationFailure("refusedBody")}
          secondaryCta={{ label: auth("login"), onClick: () => router.replace(ROUTES.LOGIN) }}
        />
      </div>
    );
  }

  if (unstagedToken && !isAuthenticated) {
    return (
      <div className="flex min-h-dvh items-center justify-center p-4">
        <ErrorState
          className="w-full max-w-md"
          title={t("invitationNotStaged")}
          description={t("invitationNotStagedHint")}
          cta={{ label: t("retryInvitation"), onClick: () => void retryStaging(unstagedToken) }}
        />
      </div>
    );
  }

  if (user?.mfa_required && !user.mfa_verified) return <MfaSetupGate userId={user.id} />;
  return <>{children}</>;
}
