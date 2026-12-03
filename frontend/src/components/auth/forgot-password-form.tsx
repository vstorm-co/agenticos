"use client";

import { useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { ArrowLeft, ArrowRight, Mail } from "lucide-react";

import { useBranding } from "@/components/branding/branding-provider";
import { ProviderSignIn } from "@/components/auth/provider-sign-in";
import { AuthHeading } from "@/components/auth/auth-heading";
import { Button, Input, Label } from "@/components/ui";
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
      <div className="space-y-7 text-center">
        <div className="bg-muted text-muted-foreground mx-auto flex h-14 w-14 items-center justify-center rounded-2xl">
          <Mail className="text-foreground h-6 w-6" />
        </div>
        <div className="space-y-2">
          <span className="text-muted-foreground text-sm font-medium">{t("checkYourInbox")}</span>
          <AuthHeading>
            {t.rich("linkSentHeading", { em: (chunks) => <em>{chunks}</em> })}
          </AuthHeading>
          <p className="text-foreground/70 text-sm">
            {t.rich("resetLinkSent", {
              email,
              strong: (chunks) => <span className="text-foreground font-medium">{chunks}</span>,
            })}
          </p>
        </div>
        <Link
          href={signInHref}
          className="text-foreground/65 hover:text-foreground inline-flex items-center gap-2 text-sm font-medium"
        >
          <ArrowLeft className="h-4 w-4" />
          {t("backSign")}
        </Link>
      </div>
    );
  }

  return (
    <div className="space-y-8">
      <div className="space-y-2">
        <span className="text-muted-foreground text-sm font-medium">
          {t("forgotPasswordPrompt")}
        </span>
        <AuthHeading>{t.rich("forgotHeading", { em: (chunks) => <em>{chunks}</em> })}</AuthHeading>
        <p className="text-foreground/65 text-sm">{t("dropYourEmailBelow")}</p>
      </div>

      <form onSubmit={handleSubmit} className="space-y-5" aria-busy={isLoading}>
        <div className="space-y-1.5">
          <Label htmlFor="email" className="text-foreground text-sm font-medium">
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

        <Button type="submit" disabled={isLoading} size="lg" className="w-full">
          {isLoading ? (
            t("sending")
          ) : (
            <>
              {t("sendResetLink")}
              <ArrowRight className="ml-2 h-4 w-4" />
            </>
          )}
        </Button>

        <Link
          href={signInHref}
          className="text-muted-foreground hover:text-foreground mt-2 inline-flex items-center gap-2 text-sm font-medium"
        >
          <ArrowLeft className="h-4 w-4" />
          {t("backSign2")}
        </Link>
      </form>
    </div>
  );
}
