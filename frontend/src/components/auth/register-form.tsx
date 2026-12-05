"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { Check, X } from "lucide-react";

import { getErrorMessage } from "@/lib/api-error";
import { useBranding } from "@/components/branding/branding-provider";
import { OAuthBlock } from "@/components/auth/oauth-buttons";
import { SignupClosed } from "@/components/auth/signup-closed";
import { SignupPolicyNotice } from "@/components/auth/signup-policy-notice";
import { LegalAnchor } from "@/components/legal/legal-anchor";
import { ProviderSignIn } from "@/components/auth/provider-sign-in";
import { AuthHeading } from "@/components/auth/auth-heading";
import { ConfirmEmailSent } from "@/components/auth/confirm-email-sent";
import { Button, Input, Label } from "@/components/ui";
import { AUTH_FIELD } from "@/components/auth/auth-field";
import { useAuth } from "@/hooks";
import { ApiError } from "@/lib/api-client";
import { ROUTES } from "@/lib/constants";
import { confirmationRequired } from "@/lib/email-confirmation";
import { postRegistrationDestination } from "@/lib/auth-landing";
import { invitationFlowFrom } from "@/lib/invitation-links";
import { useStagedInvitation } from "@/hooks/use-staged-invitation";
import { InvitationBanner } from "@/components/auth/invitation-banner";
import { privacyLink, termsLink } from "@/lib/legal-links";
import { EMAIL_RE, getPasswordStrength } from "@/lib/utils";

export function RegisterForm() {
  const tErrors = useTranslations("errors");

  const t = useTranslations("auth");
  const router = useRouter();
  const { register, login } = useAuth();
  const search = useSearchParams();
  const returnTo = search.get("returnTo");
  // Reached from an invitation when the landing it carries is the staged pending
  // page for a flow. The token itself is no longer here - it was exchanged for an
  // httpOnly handle before login (#1414) - so that flow's cookie, forwarded by the
  // register proxy, is what admits an address the sign-up policy would otherwise
  // refuse, and what admits a shareable link constraining no address at all (#916).
  const invitationFlow = invitationFlowFrom(returnTo);
  const invited = invitationFlow !== null;
  const branding = useBranding();
  const terms = termsLink(branding);
  const privacy = privacyLink(branding);
  const invitation = useStagedInvitation(returnTo);
  // An invitation sent to an address can only be accepted by an account under that
  // address, so the form takes it as given rather than letting a typo strand the
  // invitee in an account the invitation refuses.
  const invitedEmail = invitation?.email ?? null;
  const [typedEmail, setEmail] = useState("");
  const email = invitedEmail ?? typedEmail;
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [emailTouched, setEmailTouched] = useState(false);
  const [linkSent, setLinkSent] = useState(false);

  const emailValid = !email || EMAIL_RE.test(email);
  const strength = useMemo(() => getPasswordStrength(password), [password]);
  const passwordsMatch = !confirmPassword || password === confirmPassword;
  const passwordLongEnough = !password || password.length >= 8;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");

    if (!EMAIL_RE.test(email)) {
      setError(t("pleaseEnterValidEmail2"));
      return;
    }
    if (password.length < 8) {
      setError(t("passwordMustBeAt"));
      return;
    }
    if (password !== confirmPassword) {
      setError(t("passwordsDoNotMatch2"));
      toast.error(t("passwordsDoNotMatch3"));
      return;
    }

    setIsLoading(true);
    try {
      await register(
        {
          email,
          password,
          full_name: name || undefined,
        },
        invitationFlow,
      );
      toast.success(t("registerSuccess"));
      // Setup is the first screen for every new account; one created from an
      // invitation joins its organization first, on the pending landing.
      const destination = postRegistrationDestination(returnTo);
      try {
        await login({ email, password }, destination);
      } catch (signInError) {
        if (confirmationRequired(signInError)) {
          setLinkSent(true);
          return;
        }
        // Account creation succeeded. A failed session must lead to sign-in,
        // not invite the person to register the same account a second time.
        router.push(`${ROUTES.LOGIN}?registered=true&returnTo=${encodeURIComponent(destination)}`);
      }
    } catch (err) {
      const message =
        err instanceof ApiError ? getErrorMessage(err, tErrors) : t("registrationFailedPleaseTry");
      setError(message);
      toast.error(message);
      // Only a refusal re-enables the form: after success the page is navigating
      // away, and a live Register button there reads as the attempt having failed.
      setIsLoading(false);
    }
  };

  // Before the heading, not inside the form: on a closed deployment there is no
  // form to show, and every hook above has already run so the early return is
  // still the same component.
  if (!branding.passwordSignInEnabled) return <ProviderSignIn invitation={invitation} />;

  if (branding.signupMode === "closed") {
    return <SignupClosed invited={invited} returnTo={returnTo} />;
  }

  if (linkSent) return <ConfirmEmailSent email={email} onBack={() => router.push(ROUTES.LOGIN)} />;

  return (
    <div className="space-y-6">
      {invitation && <InvitationBanner invitation={invitation} action="signUp" />}
      <div className="space-y-1.5">
        <AuthHeading>{t("createHeading")}</AuthHeading>
        <p className="text-muted-foreground text-[13px] leading-5">{t("createLead")}</p>
      </div>

      {!invitation && <SignupPolicyNotice invited={invited} />}

      <form method="post" onSubmit={handleSubmit} className="space-y-3">
        <div className="space-y-1.5">
          <Label htmlFor="name" className="text-foreground text-[13px] font-medium">
            {t("nameOptional")}
          </Label>
          <Input
            id="name"
            type="text"
            placeholder={t("namePlaceholder")}
            value={name}
            onChange={(e) => setName(e.target.value)}
            disabled={isLoading}
            autoComplete="name"
            className={AUTH_FIELD}
          />
        </div>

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
            readOnly={invitedEmail !== null}
            onBlur={() => setEmailTouched(true)}
            required
            disabled={isLoading}
            autoComplete="email"
            className={AUTH_FIELD}
            aria-invalid={Boolean(emailTouched && email && !emailValid)}
          />
          {emailTouched && email && !emailValid && (
            <p className="text-destructive-ink text-xs">{t("emailRequired")}</p>
          )}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="password" className="text-foreground text-[13px] font-medium">
            {t("password")}
          </Label>
          <Input
            id="password"
            type="password"
            placeholder={t("atLeast8Characters")}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            disabled={isLoading}
            autoComplete="new-password"
            className={AUTH_FIELD}
            aria-invalid={Boolean(password && !passwordLongEnough)}
          />
          {password && (
            <div className="space-y-1.5 pt-1">
              <div className="flex gap-1">
                {[1, 2, 3, 4].map((i) => (
                  <div
                    key={i}
                    className={`h-1 flex-1 rounded-full transition-colors ${
                      i <= strength.score ? strength.color : "bg-foreground/10"
                    }`}
                  />
                ))}
              </div>
              <div className="flex items-center justify-between">
                <p className="text-muted-foreground text-xs font-medium">{strength.label}</p>
                <div className="flex items-center gap-1.5 text-xs">
                  {password.length >= 8 ? (
                    <span className="text-brand inline-flex items-center gap-1">
                      <Check className="h-3 w-3" />
                      {t("n8Chars")}
                    </span>
                  ) : (
                    <span className="text-muted-foreground inline-flex items-center gap-1">
                      <X className="h-3 w-3" />
                      {t("n8Chars2")}
                    </span>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="confirmPassword" className="text-foreground text-[13px] font-medium">
            {t("confirmPassword")}
          </Label>
          <Input
            id="confirmPassword"
            type="password"
            placeholder={t("repeatPassword")}
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            required
            disabled={isLoading}
            autoComplete="new-password"
            className={AUTH_FIELD}
            aria-invalid={Boolean(confirmPassword && !passwordsMatch)}
          />
          {confirmPassword && !passwordsMatch && (
            <p className="text-destructive-ink inline-flex items-center gap-1 text-xs">
              <X className="h-3 w-3" />
              {t("passwordMismatch")}
            </p>
          )}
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
          {isLoading ? t("creatingAccount") : t("register")}
        </Button>
      </form>

      <p className="text-muted-foreground text-center text-xs">
        {t("hasAccount")}{" "}
        <Link
          href={
            returnTo ? `${ROUTES.LOGIN}?returnTo=${encodeURIComponent(returnTo)}` : ROUTES.LOGIN
          }
          className="text-foreground hover:text-foreground/80 font-medium underline underline-offset-4"
        >
          {t("login")}
        </Link>
      </p>

      {/* The staged invitation travels with the provider too, as its httpOnly
          handle attached same-origin (#1414): an `invite_only` deployment otherwise
          refuses the button beside a form that accepts the same person. */}
      <OAuthBlock variant="signup" returnTo={returnTo} />

      {/* Fine print last, as it applies to every way of signing up above it. */}
      <p className="text-muted-foreground pt-2 text-xs leading-5">
        {t.rich("agreeToTerms", {
          terms: (chunks) => <LegalAnchor link={terms}>{chunks}</LegalAnchor>,
          privacy: (chunks) => <LegalAnchor link={privacy}>{chunks}</LegalAnchor>,
        })}
      </p>
    </div>
  );
}
