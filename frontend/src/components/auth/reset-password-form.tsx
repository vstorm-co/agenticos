"use client";

import { useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useTranslations } from "next-intl";
import { X } from "lucide-react";
import { toast } from "sonner";

import { getErrorMessage } from "@/lib/api-error";
import { useBranding } from "@/components/branding/branding-provider";
import { ProviderSignIn } from "@/components/auth/provider-sign-in";
import { AuthHeading } from "@/components/auth/auth-heading";
import { BackToSignIn } from "@/components/auth/back-to-sign-in";
import { AUTH_FIELD } from "@/components/auth/auth-field";
import { Button, Input, Label } from "@/components/ui";
import { RevokeCredentialsChoice } from "@/components/settings/acting-credentials";
import { apiClient, ApiError } from "@/lib/api-client";
import { signInPageHref } from "@/lib/auth-landing";
import { ROUTES } from "@/lib/constants";
import { getPasswordStrength } from "@/lib/utils";

interface Props {
  token: string;
}

/**
 * Set a new password from an emailed link, then sign in where the visitor was headed.
 *
 * The link carries the `returnTo` the reset was requested with - an invitation's
 * pending landing, typically - and the sign-in page it sends on to keeps it (#3730).
 */
export function ResetPasswordForm({ token }: Props) {
  const branding = useBranding();
  const tErrors = useTranslations("errors");

  const t = useTranslations("auth.resetPassword");
  const tc = useTranslations("actingCredentials");
  const router = useRouter();
  const signInHref = signInPageHref(ROUTES.LOGIN, useSearchParams().get("returnTo"));
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [revokeCredentials, setRevokeCredentials] = useState(false);

  const { score } = useMemo(() => getPasswordStrength(password), [password]);
  const strengthLabel = useMemo(() => {
    if (!password) return "";
    if (score <= 1) return t("strengthWeak");
    if (score <= 2) return t("strengthFair");
    if (score <= 3) return t("strengthGood");
    return t("strengthStrong");
  }, [score, password, t]);
  const matches = !confirm || password === confirm;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    if (password.length < 8) {
      setError(t("minLength"));
      return;
    }
    if (password !== confirm) {
      setError(t("passwordsDontMatch"));
      return;
    }
    setSubmitting(true);
    try {
      await apiClient.post("/auth/password-reset/confirm", {
        token,
        new_password: password,
        revoke_credentials: revokeCredentials,
      });
      toast.success(revokeCredentials ? tc("passwordResetAndRevoked") : t("successToast"));
      router.push(signInHref);
    } catch (err) {
      const msg = err instanceof ApiError ? getErrorMessage(err, tErrors) : t("invalidLink");
      setError(msg);
      setSubmitting(false);
    }
  };

  if (!branding.passwordSignInEnabled) return <ProviderSignIn />;

  return (
    <div className="space-y-6">
      <div className="space-y-1.5">
        <AuthHeading>{t("heading")}</AuthHeading>
        <p className="text-muted-foreground text-[13px] leading-5">{t("intro")}</p>
      </div>

      <form method="post" onSubmit={handleSubmit} className="space-y-3">
        <div className="space-y-1.5">
          <Label htmlFor="new-pw" className="text-foreground text-[13px] font-medium">
            {t("newPassword")}
          </Label>
          <Input
            id="new-pw"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            autoComplete="new-password"
            disabled={submitting}
            className={AUTH_FIELD}
          />
          {password && (
            <div className="space-y-1.5 pt-1">
              <div
                role="progressbar"
                aria-valuemin={0}
                aria-valuemax={4}
                aria-valuenow={Math.min(score, 4)}
                aria-label={strengthLabel}
                className="flex gap-1"
              >
                {[1, 2, 3, 4].map((i) => (
                  <div
                    key={i}
                    className={`h-1 flex-1 rounded-full transition-colors ${
                      i <= score ? "bg-brand" : "bg-foreground/10"
                    }`}
                  />
                ))}
              </div>
              <p aria-live="polite" className="text-muted-foreground text-xs font-medium">
                {strengthLabel}
              </p>
            </div>
          )}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="confirm-pw" className="text-foreground text-[13px] font-medium">
            {t("confirm")}
          </Label>
          <Input
            id="confirm-pw"
            type="password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            required
            autoComplete="new-password"
            disabled={submitting}
            className={AUTH_FIELD}
            aria-invalid={Boolean(confirm && !matches)}
          />
          {confirm && !matches && (
            <p className="text-destructive-ink inline-flex items-center gap-1 text-xs">
              <X className="h-3 w-3" />
              {t("passwordsDontMatch")}
            </p>
          )}
        </div>

        <RevokeCredentialsChoice
          checked={revokeCredentials}
          onCheckedChange={setRevokeCredentials}
          disabled={submitting}
        />

        {error && (
          <p
            role="alert"
            className="border-destructive/35 bg-destructive/[0.07] text-foreground rounded-lg border px-3 py-2 text-sm"
          >
            {error}
          </p>
        )}

        <Button type="submit" disabled={submitting} className="mt-1 w-full md:h-9">
          {submitting ? t("submitting") : t("submit")}
        </Button>
      </form>

      <BackToSignIn href={signInHref} label={t("backToSignIn")} />
    </div>
  );
}
