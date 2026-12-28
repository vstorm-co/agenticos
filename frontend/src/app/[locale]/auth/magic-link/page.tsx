"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { MfaChallengeForm } from "@/components/auth/mfa-challenge-form";
import { AuthStatus, linkRefusal } from "@/components/auth/auth-status";
import { Button } from "@/components/ui/button";
import { getErrorMessage } from "@/lib/api-error";
import { apiClient } from "@/lib/api-client";
import type { MfaChallenge } from "@/lib/mfa-api";
import { useReauthenticate } from "@/hooks/use-auth";
import { goToDestination, postSignInDestination } from "@/lib/auth-landing";
import { ROUTES } from "@/lib/constants";

interface MagicLinkVerified {
  return_to?: string | null;
  password_cleared?: boolean;
}

/**
 * Magic-link verification page.
 *
 * Flow: user clicks the email link → arrives here with `?token=...` →
 * we POST the token to `/auth/magic-link/verify`, which signs them in via
 * the standard Set-Cookie flow → redirect to the shared post-sign-in
 * destination.
 */
export default function MagicLinkVerifyPage() {
  const tErrors = useTranslations("errors");

  const t = useTranslations("auth.magicLink");
  const recovery = useTranslations("pages.auth");
  const router = useRouter();
  const params = useSearchParams();
  const token = params.get("token");
  // A link with no token is an error before anything runs, so it is the initial
  // state rather than something an effect corrects a render later.
  const [state, setState] = useState<"verifying" | "success" | "error">(
    token ? "verifying" : "error",
  );
  const [challenge, setChallenge] = useState<string | null>(null);
  const [error, setError] = useState<string>(token ? "" : t("errorMissingToken"));

  const reauthenticate = useReauthenticate();

  useEffect(() => {
    if (!token) return;
    let active = true;
    apiClient
      .post<MagicLinkVerified | MfaChallenge>("/auth/magic-link/verify", { token })
      .then(async (verified) => {
        if (!active) return;
        if (verified && "mfa_required" in verified) {
          setChallenge(verified.challenge);
          return;
        }
        // The link may be for a different account than the tab already had.
        await reauthenticate();
        if (!active) return;
        setState("success");
        if (verified?.password_cleared) toast.warning(t("passwordCleared"));
        // The path travels in the token rather than in `sessionStorage`, which
        // is what the OAuth round trip uses and which is empty here: a magic
        // link is followed from an email, in another tab and often another
        // application (#1214). `postSignInDestination` still decides whether it
        // is safe to honour, and `goToDestination` picks the navigation that
        // survives a fragment - the two halves the password form and the OAuth
        // callback already share.
        // A password set before the address was confirmed was ended with it; the
        // reset page is where the person sets one again.
        goToDestination(
          verified?.password_cleared
            ? ROUTES.FORGOT_PASSWORD
            : postSignInDestination(verified?.return_to),
          (href) => router.replace(href),
        );
      })
      .catch((err: unknown) => {
        if (!active) return;
        setState("error");
        setError(linkRefusal(err) ? getErrorMessage(err, tErrors) : t("errorInvalid"));
      });
    return () => {
      active = false;
    };
  }, [token, router, t, reauthenticate, tErrors]);

  if (challenge) {
    return (
      <main
        id="main"
        className="bg-background min-h-app-view flex flex-col items-center justify-center px-6 py-10"
      >
        <div className="w-full max-w-sm">
          <MfaChallengeForm
            onBack={() => router.replace(ROUTES.LOGIN)}
            onVerify={async (code) => {
              const result = await apiClient.post<MagicLinkVerified>("/auth/mfa/verify", {
                challenge,
                code,
              });
              await reauthenticate();
              if (result.password_cleared) toast.warning(t("passwordCleared"));
              goToDestination(
                result.password_cleared
                  ? ROUTES.FORGOT_PASSWORD
                  : postSignInDestination(result.return_to),
                (href) => router.replace(href),
              );
            }}
          />
        </div>
      </main>
    );
  }
  if (state === "verifying") {
    return (
      <AuthStatus tone="working" heading={t("verifying")}>
        {t("verifyingHint")}
      </AuthStatus>
    );
  }
  if (state === "success") {
    return (
      <AuthStatus tone="done" heading={t("success")}>
        {t("successHint")}
      </AuthStatus>
    );
  }
  return (
    <AuthStatus
      tone="failed"
      heading={t("errorHeading")}
      actions={
        <>
          <Button asChild>
            <Link href={ROUTES.FORGOT_PASSWORD}>{recovery("resetPassword")}</Link>
          </Button>
          <Button asChild variant="outline">
            <Link href={ROUTES.LOGIN}>{t("signInWithPassword")}</Link>
          </Button>
        </>
      }
    >
      {error}
    </AuthStatus>
  );
}
