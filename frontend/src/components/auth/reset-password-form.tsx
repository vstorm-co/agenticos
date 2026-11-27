"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useTranslations } from "next-intl";
import { ArrowLeft, ArrowRight, Check, X } from "lucide-react";
import { toast } from "sonner";

import { getErrorMessage } from "@/lib/api-error";
import { useBranding } from "@/components/branding/branding-provider";
import { ProviderSignIn } from "@/components/auth/provider-sign-in";
import { AuthHeading } from "@/components/auth/auth-heading";
import { Button, Checkbox, Input, Label } from "@/components/ui";
import { apiClient, ApiError } from "@/lib/api-client";
import { ROUTES } from "@/lib/constants";
import { getPasswordStrength } from "@/lib/utils";

interface Props {
  token: string;
}

export function ResetPasswordForm({ token }: Props) {
  const branding = useBranding();
  const tErrors = useTranslations("errors");

  const t = useTranslations("auth.resetPassword");
  const router = useRouter();
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [revokeCredentials, setRevokeCredentials] = useState(true);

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
      toast.success(t("successToast"));
      router.push(ROUTES.LOGIN);
    } catch (err) {
      const msg = err instanceof ApiError ? getErrorMessage(err, tErrors) : t("invalidLink");
      setError(msg);
      setSubmitting(false);
    }
  };

  if (!branding.passwordSignInEnabled) return <ProviderSignIn />;

  return (
    <div className="space-y-8">
      <div className="space-y-2">
        <span className="text-muted-foreground text-sm font-medium">{t("eyebrow")}</span>
        <AuthHeading>{t("heading")}</AuthHeading>
        <p className="text-foreground/65 text-sm">{t("intro")}</p>
      </div>

      <form onSubmit={handleSubmit} className="space-y-5">
        <div className="space-y-1.5">
          <Label htmlFor="new-pw" className="text-foreground text-sm font-medium">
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
          <Label htmlFor="confirm-pw" className="text-foreground text-sm font-medium">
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
            aria-invalid={Boolean(confirm && !matches)}
          />
          {confirm && !matches && (
            <p className="text-destructive inline-flex items-center gap-1 text-xs">
              <X className="h-3 w-3" />
              {t("passwordsDontMatch")}
            </p>
          )}
          {confirm && matches && (
            <p className="text-brand inline-flex items-center gap-1 text-xs">
              <Check className="h-3 w-3" />
              {t("passwordsMatch")}
            </p>
          )}
        </div>

        <div className="flex items-start gap-2">
          <Checkbox
            id="revoke-credentials"
            checked={revokeCredentials}
            disabled={submitting}
            onCheckedChange={(checked) => setRevokeCredentials(checked === true)}
          />
          <Label htmlFor="revoke-credentials" className="text-sm leading-snug font-normal">
            {t("revokeCredentials")}
          </Label>
        </div>

        {error && (
          <p className="border-destructive/35 bg-destructive/[0.07] text-foreground rounded-lg border px-3 py-2 text-sm">
            {error}
          </p>
        )}

        <Button type="submit" disabled={submitting} size="lg" className="w-full">
          {submitting ? (
            t("submitting")
          ) : (
            <>
              {t("submit")}
              <ArrowRight className="ml-2 h-4 w-4" />
            </>
          )}
        </Button>

        <Link
          href={ROUTES.LOGIN}
          className="text-muted-foreground hover:text-foreground inline-flex items-center gap-2 text-sm font-medium"
        >
          <ArrowLeft className="h-4 w-4" />
          {t("backToSignIn")}
        </Link>
      </form>
    </div>
  );
}
