"use client";

import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";

import { useBranding } from "@/components/branding/branding-provider";
import { ProviderSignIn } from "@/components/auth/provider-sign-in";
import { AuthHeading } from "@/components/auth/auth-heading";
import { BackToSignIn } from "@/components/auth/back-to-sign-in";
import { Button, Input, Label } from "@/components/ui";
import { AUTH_FIELD } from "@/components/auth/auth-field";
import { apiClient, ApiError } from "@/lib/api-client";
import { honouredReturnTo, signInPageHref } from "@/lib/auth-landing";
import { ROUTES } from "@/lib/constants";
import { EMAIL_RE } from "@/lib/utils";

/**
 * Ask for a password reset link, keeping where the visitor was headed.
 *
 * The `returnTo` the sign-in page was given travels in the request and comes back in
 * the emailed link, so an invitee who forgot their password still lands on their
 * invitation once the new one is set (#3730). Only a path a fresh session would
 * honour is sent: the backend refuses anything else, and the email is where an open
 * redirect would do its damage.
 */
export function ForgotPasswordForm() {
  const branding = useBranding();
  const t = useTranslations("auth");
  const returnTo = useSearchParams().get("returnTo");
  const signInHref = signInPageHref(ROUTES.LOGIN, returnTo);
  const [email, setEmail] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [error, setError] = useState("");

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!EMAIL_RE.test(email)) {
      setError(t("pleaseEnterValidEmail"));
      return;
    }
    setError("");
    setIsLoading(true);

    try {
      const destination = honouredReturnTo(returnTo);
      await apiClient.post(
        "/auth/password-reset/request",
        destination ? { email, return_to: destination } : { email },
      );
    } catch (err) {
      // Treat "not found" the same as success to avoid email enumeration.
      if (!(err instanceof ApiError) || err.status !== 404) {
        setError(t("somethingWentWrongPlease"));
        setIsLoading(false);
        return;
      }
    }
    setSubmitted(true);
    setIsLoading(false);
  };

  if (!branding.passwordSignInEnabled) return <ProviderSignIn />;

  if (submitted) {
    return (
      <div className="space-y-6">
        <div className="space-y-1.5">
          <AuthHeading>{t("checkYourInbox")}</AuthHeading>
          <p className="text-muted-foreground text-[13px] leading-5 wrap-anywhere">
            {t.rich("resetLinkSent", {
              email,
              strong: (chunks) => <span className="text-foreground font-medium">{chunks}</span>,
            })}
          </p>
        </div>
        <BackToSignIn href={signInHref} label={t("backSign")} />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="space-y-1.5">
        <AuthHeading>{t("forgotHeading")}</AuthHeading>
        <p className="text-muted-foreground text-[13px] leading-5">{t("dropYourEmailBelow")}</p>
      </div>

      <form onSubmit={handleSubmit} className="space-y-3" aria-busy={isLoading}>
        <div className="space-y-1.5">
          <Label htmlFor="email" className="text-foreground text-[13px] font-medium">
            {t("email")}
          </Label>
          <Input
            id="email"
            type="email"
            placeholder={t("emailPlaceholder")}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
            disabled={isLoading}
            autoComplete="email"
            className={AUTH_FIELD}
          />
        </div>

        {error && (
          <p
            role="alert"
            className="border-destructive/35 bg-destructive/[0.07] text-foreground rounded-lg border px-3 py-2 text-sm"
          >
            {error}
          </p>
        )}

        <Button type="submit" disabled={isLoading} className="mt-1 w-full md:h-9">
          {isLoading ? t("sending") : t("sendResetLink")}
        </Button>
      </form>

      <BackToSignIn href={signInHref} label={t("backSign")} />
    </div>
  );
}
