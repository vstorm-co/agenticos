"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";

import { AuthStatus, linkRefusal } from "@/components/auth/auth-status";
import { Button } from "@/components/ui/button";
import { getErrorMessage } from "@/lib/api-error";
import { apiClient } from "@/lib/api-client";
import { ROUTES } from "@/lib/constants";

/**
 * Confirming an address a change was requested for.
 *
 * Followed from the *new* address, which is routinely a different browser from
 * the one that asked for the change - so this page signs nobody in and needs no
 * session. The token is the whole of the proof, and the account keeps using its
 * previous address until this call succeeds (#1772).
 *
 * The same shape as the magic-link landing beside it, minus the sign-in: there
 * is no destination to return to, because whoever follows this link may not be
 * signed in anywhere.
 */
export default function EmailChangeConfirmPage() {
  const t = useTranslations("auth.emailChange");
  const tErrors = useTranslations("errors");
  const params = useSearchParams();
  const token = params.get("token");
  // A link with no token is an error before anything runs, so it is the initial
  // state rather than something an effect corrects a render later.
  const [state, setState] = useState<"confirming" | "success" | "error">(
    token ? "confirming" : "error",
  );
  const [error, setError] = useState<string>(token ? "" : t("errorMissingToken"));

  useEffect(() => {
    if (!token) return;
    let active = true;
    apiClient
      .post("/auth/email-change/confirm", { token })
      .then(() => {
        if (!active) return;
        setState("success");
      })
      .catch((err: unknown) => {
        if (!active) return;
        setState("error");
        setError(linkRefusal(err) ? getErrorMessage(err, tErrors) : t("errorInvalid"));
      });
    return () => {
      active = false;
    };
  }, [token, t, tErrors]);

  const signIn = (
    <Button asChild variant={state === "confirming" ? "outline" : "default"}>
      <Link href={ROUTES.LOGIN}>{t("signIn")}</Link>
    </Button>
  );
  if (state === "confirming") return <AuthStatus tone="working" heading={t("confirming")} />;
  if (state === "success") {
    return (
      <AuthStatus tone="done" heading={t("success")} actions={signIn}>
        {t("successHint")}
      </AuthStatus>
    );
  }
  return (
    <AuthStatus tone="failed" heading={t("errorHeading")} actions={signIn}>
      {error}
    </AuthStatus>
  );
}
