"use client";

import { useCallback, useEffect, useState } from "react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useAuthStore } from "@/stores";
import { readSession, sessionUnavailable, stayOffline, useAdoptSession } from "@/hooks/use-auth";
import { ROUTES } from "@/lib/constants";
import { isSignInPage } from "@/lib/auth-landing";
import { CONFIRMATION_REASON, confirmationRequired } from "@/lib/email-confirmation";
import { invitationTokenFrom, pendingLandingFor } from "@/lib/invitation-links";
import { stageInvitation } from "@/lib/invitation-staging";
import type { User } from "@/types";
import { ErrorState } from "@/components/states";
import { Spinner } from "@/components/ui";
import { useTranslations } from "next-intl";

export function AuthGuard({ children }: { children: React.ReactNode }) {
  const t = useTranslations("layout");
  const router = useRouter();
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated);
  // Through the same door as every other sign-in. This guard wraps the whole
  // dashboard and re-reads `/auth/me` whenever it finds nobody signed in, so
  // after the first auth check it is the only thing in the tab that can learn
  // the identity has changed - and it used to write the answer straight into
  // the store, leaving the previous account's cache under the new one.
  const adoptSession = useAdoptSession();
  const [checking, setChecking] = useState(!isAuthenticated);
  const [unavailable, setUnavailable] = useState(false);
  const [attempt, setAttempt] = useState(0);
  // The invitation token whose staging failed, kept so the retry has it. The URL
  // still carries it too: the guard does not leave the link until the exchange has
  // succeeded, because the token is the only credential the invitee holds.
  const [unstagedToken, setUnstagedToken] = useState<string | null>(null);

  // Exchange the token for an httpOnly-cookie handle before the sign-in detour, so
  // it never rides `returnTo`, browser history or `sessionStorage` (#1414). The
  // landing carries only the flow id; an invalid token is reported there, once there
  // is a session to report to. A staging the server refused - transiently, or with a
  // rate limit - keeps the invitee here to try again rather than sending them to sign
  // in with nothing staged to come back to.
  const stageAndGo = useCallback(
    async (token: string) => {
      const flow = await stageInvitation(token);
      if (flow) {
        setUnstagedToken(null);
        router.replace(`${ROUTES.LOGIN}?returnTo=${encodeURIComponent(pendingLandingFor(flow))}`);
      } else {
        setUnstagedToken(token);
      }
    },
    [router],
  );

  // `unconfirmed`: the session ended because the account's address must be
  // confirmed first, which the sign-in page explains.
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

  useEffect(() => {
    if (isAuthenticated) return;

    const verify = async () => {
      try {
        const { access_token, ...user } = await readSession();
        adoptSession(user as User, access_token ?? null);
      } catch (error) {
        // The apps opened without a network: the account they kept stays
        // signed in, and reads its copy on the device (#2097). This check runs
        // even then, because the first render is the hydration's, before the
        // persisted account is read.
        if (stayOffline(error)) return;
        if (sessionUnavailable(error)) {
          setUnavailable(true);
          return;
        }
        await signInAgain(confirmationRequired(error));
      } finally {
        setChecking(false);
      }
    };

    verify();
  }, [isAuthenticated, adoptSession, signInAgain, attempt]);

  const retryStaging = async (token: string) => {
    setChecking(true);
    try {
      await stageAndGo(token);
    } finally {
      setChecking(false);
    }
  };

  if (checking && !isAuthenticated) {
    return (
      <div className="flex h-dvh items-center justify-center" role="status" aria-live="polite">
        <Spinner className="text-muted-foreground h-6 w-6" />
        <span className="sr-only">{t("checkingAuthentication")}</span>
      </div>
    );
  }

  if (unavailable && !isAuthenticated) {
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

  return <>{children}</>;
}
