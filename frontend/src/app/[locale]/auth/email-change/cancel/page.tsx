"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { AlertCircle, CheckCircle2, Loader2 } from "lucide-react";

import { AuthHeading } from "@/components/auth/auth-heading";
import { getErrorMessage } from "@/lib/api-error";
import { apiClient, ApiError } from "@/lib/api-client";
import { ROUTES } from "@/lib/constants";

/**
 * Cancelling an address change, from the link the account's current address was sent.
 *
 * Signs nobody in and needs no session: whoever asked for the change may be
 * holding it. The link cancels the one request it was sent for, once.
 */
export default function EmailChangeCancelPage() {
  const t = useTranslations("auth.emailChangeCancel");
  const tErrors = useTranslations("errors");
  const params = useSearchParams();
  const token = params.get("token");
  // A link with no token is an error before anything runs, so it is the initial
  // state rather than something an effect corrects a render later.
  const [state, setState] = useState<"cancelling" | "success" | "error">(
    token ? "cancelling" : "error",
  );
  const [error, setError] = useState<string>(token ? "" : t("errorMissingToken"));

  useEffect(() => {
    if (!token) return;
    let active = true;
    apiClient
      .post("/auth/email-change/cancel", { token })
      .then(() => {
        if (!active) return;
        setState("success");
      })
      .catch((err: unknown) => {
        if (!active) return;
        setState("error");
        setError(err instanceof ApiError ? getErrorMessage(err, tErrors) : t("errorInvalid"));
      });
    return () => {
      active = false;
    };
  }, [token, t, tErrors]);

  return (
    <main
      id="main"
      className="bg-background flex min-h-dvh flex-col items-center justify-center px-6 py-10"
    >
      <div
        role="status"
        className="grid min-h-72 w-full max-w-md content-center gap-6 text-center wrap-anywhere"
      >
        {state === "cancelling" && (
          <>
            <Loader2 className="text-foreground/70 mx-auto h-10 w-10 animate-spin" />
            <AuthHeading>{t("cancelling")}</AuthHeading>
          </>
        )}
        {state === "success" && (
          <>
            <CheckCircle2 className="text-brand mx-auto h-10 w-10" />
            <AuthHeading>{t("success")}</AuthHeading>
            <p className="text-muted-foreground text-sm">{t("successHint")}</p>
          </>
        )}
        {state === "error" && (
          <>
            <AlertCircle className="text-destructive mx-auto h-10 w-10" />
            <AuthHeading>{t("errorHeading")}</AuthHeading>
            <p className="text-muted-foreground text-sm">{error}</p>
          </>
        )}
        <div className="flex flex-wrap items-center justify-center gap-2 pt-2">
          <Link
            href={ROUTES.LOGIN}
            className="border-foreground/15 hover:border-foreground/40 text-foreground inline-flex h-10 items-center gap-2 rounded-full border px-4 text-sm font-medium transition-colors"
          >
            {t("signIn")}
          </Link>
        </div>
      </div>
    </main>
  );
}
