"use client";

import { useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";

import { AuthStatus, linkRefusal } from "@/components/auth/auth-status";
import { Button } from "@/components/ui";
import { getErrorMessage } from "@/lib/api-error";
import { apiClient } from "@/lib/api-client";
import { ROUTES } from "@/lib/constants";

/**
 * Cancelling an address change, from the link the account's current address was sent.
 *
 * Signs nobody in and needs no session: whoever asked for the change may be
 * holding it. The link cancels the one request it was sent for, once, and only
 * when the person clicks: a mail scanner opening the link cancels nothing.
 */
export default function EmailChangeCancelPage() {
  const t = useTranslations("auth.emailChangeCancel");
  const tErrors = useTranslations("errors");
  const params = useSearchParams();
  const token = params.get("token");
  const [state, setState] = useState<"ready" | "cancelling" | "success" | "error">(
    token ? "ready" : "error",
  );
  const [error, setError] = useState<string>(token ? "" : t("errorMissingToken"));

  async function cancel(link: string) {
    setState("cancelling");
    try {
      await apiClient.post("/auth/email-change/cancel", { token: link });
      setState("success");
    } catch (err) {
      setState("error");
      setError(linkRefusal(err) ? getErrorMessage(err, tErrors) : t("errorInvalid"));
    }
  }

  const signIn = (
    <Button asChild variant={state === "ready" ? "outline" : "default"}>
      <Link href={ROUTES.LOGIN}>{t("signIn")}</Link>
    </Button>
  );
  if (state === "ready" && token) {
    return (
      <AuthStatus
        heading={t("confirmHeading")}
        actions={
          <>
            <Button onClick={() => void cancel(token)}>{t("confirm")}</Button>
            {signIn}
          </>
        }
      >
        {t("confirmHint")}
      </AuthStatus>
    );
  }
  if (state === "cancelling") return <AuthStatus tone="working" heading={t("cancelling")} />;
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
