"use client";

import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { AuthHeading } from "@/components/auth/auth-heading";
import { MfaCodeField } from "@/components/auth/mfa-code-field";
import { Button } from "@/components/ui";
import { ApiError, getErrorMessage } from "@/lib/api-error";

export function MfaChallengeForm({
  onVerify,
  onBack,
}: {
  onVerify: (code: string) => Promise<void>;
  onBack: () => void;
}) {
  const t = useTranslations("auth.mfa");
  const tErrors = useTranslations("errors");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const id = useId();
  const form = useRef<HTMLFormElement>(null);

  useEffect(() => {
    form.current?.querySelector("input")?.focus();
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const code = String(new FormData(event.currentTarget).get("code")).trim();
    setBusy(true);
    setError("");
    try {
      await onVerify(code);
    } catch (failure) {
      setError(
        failure instanceof ApiError && failure.status === 401
          ? failure.details?.reason === "mfa_factor_locked"
            ? t("factorLocked", {
                factor:
                  typeof failure.details.factor === "string" ? failure.details.factor : "other",
              })
            : t(failure.details?.reason === "mfa_expired" ? "expired" : "invalidCode")
          : getErrorMessage(failure, tErrors),
      );
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5 text-start">
      <AuthHeading>{t("title")}</AuthHeading>
      <form method="post" ref={form} onSubmit={submit} className="space-y-4">
        <MfaCodeField recovery disabled={busy} errorId={error ? id : undefined} />
        {error && (
          <p id={id} role="alert" className="text-destructive-ink text-sm">
            {error}
          </p>
        )}
        <Button type="submit" disabled={busy} className="w-full">
          {t("verify")}
        </Button>
        <Button type="button" variant="ghost" disabled={busy} onClick={onBack} className="w-full">
          {t("back")}
        </Button>
      </form>
    </div>
  );
}
