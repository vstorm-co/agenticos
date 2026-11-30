"use client";

import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { MfaCodeField } from "@/components/auth/mfa-code-field";
import { useBranding } from "@/components/branding/branding-provider";
import { QrCode } from "@/components/mobile/qr-code";
import { Button, Input, Label } from "@/components/ui";
import { useMfaSettings } from "@/hooks/use-mfa-settings";
import { useAuthStore } from "@/stores";
import { ApiError, getErrorMessage } from "@/lib/api-error";

type Step =
  | { kind: "password" }
  | { kind: "confirm"; handle: string; uri: string; key: string }
  | { kind: "recovery"; codes: string[] }
  | { kind: "disable" };

export function TotpSettings({
  userId,
  required = false,
  enrollmentOnly = false,
  onDone,
}: {
  userId: string;
  required?: boolean;
  enrollmentOnly?: boolean;
  onDone?: () => void;
}) {
  const { passwordSignInEnabled } = useBranding();
  const { status, enroll, confirm, disable } = useMfaSettings(userId, passwordSignInEnabled);
  const t = useTranslations("auth.mfa");
  const tErrors = useTranslations("errors");
  const [step, setStep] = useState<Step | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const passwordId = useId();
  const errorId = useId();
  const titleId = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const recoveryHeading = useRef<HTMLHeadingElement>(null);
  const currentStep = step?.kind;
  useEffect(() => {
    if (currentStep === "recovery") recoveryHeading.current?.focus();
    else if (currentStep) formRef.current?.querySelector("input")?.focus();
  }, [currentStep]);

  if (!passwordSignInEnabled || status.data?.available === false) {
    return required || enrollmentOnly ? (
      <p className="text-muted-foreground text-sm">{t("providerRequiredHint")}</p>
    ) : null;
  }
  if ((required || enrollmentOnly) && status.data?.enabled && step?.kind !== "recovery") {
    return <p className="text-muted-foreground text-sm">{t("verifyAgainHint")}</p>;
  }
  const enabled = status.data?.enabled === true;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!step) return;
    const form = new FormData(event.currentTarget);
    const password = String(form.get("password") ?? "");
    const code = String(form.get("code") ?? "").trim();
    setBusy(true);
    setError("");
    try {
      if (step.kind === "password") {
        const result = await enroll(password);
        setStep({
          kind: "confirm",
          handle: result.enrollment,
          uri: result.provisioning_uri,
          key: result.manual_key,
        });
      } else if (step.kind === "confirm") {
        setStep({ kind: "recovery", codes: await confirm(step.handle, code) });
      } else if (step.kind === "disable") {
        await disable(password, code);
        setStep(null);
      }
    } catch (failure) {
      const reason = failure instanceof ApiError ? failure.details?.reason : null;
      setError(
        reason === "mfa_expired"
          ? t("expired")
          : reason === "mfa_invalid_code"
            ? t("invalidCode")
            : reason === "mfa_wrong_password"
              ? t("wrongPassword")
              : getErrorMessage(failure, tErrors),
      );
    } finally {
      setBusy(false);
    }
  }

  function close() {
    setStep(null);
    setError("");
  }

  return (
    <section aria-labelledby={titleId} className="bg-card space-y-4 rounded-2xl border p-5 sm:px-6">
      <div className="space-y-1">
        <h2 id={titleId} className="font-medium">
          {t("title")}
        </h2>
        <p className="text-muted-foreground text-sm">{t("description")}</p>
      </div>
      {status.isError && (
        <Button variant="outline" onClick={() => void status.refetch()}>
          {t("retry")}
        </Button>
      )}
      {!step && status.data && (
        <Button
          variant="outline"
          onClick={() => setStep({ kind: enabled ? "disable" : "password" })}
        >
          {t(enabled ? "disable" : "enable")}
        </Button>
      )}
      {step?.kind === "recovery" && (
        <div className="space-y-3">
          <h3 ref={recoveryHeading} tabIndex={-1} className="text-sm font-medium">
            {t("recoveryHeading")}
          </h3>
          <p className="text-muted-foreground text-sm">{t("recoveryHint")}</p>
          <pre className="bg-muted overflow-auto rounded-lg p-3 text-sm">
            {step.codes.join("\n")}
          </pre>
          <Button
            onClick={() => {
              close();
              if (onDone) {
                onDone();
              } else {
                const { user, setUser } = useAuthStore.getState();
                if (user?.id === userId)
                  setUser({ ...user, mfa_verified: true, mfa_required: false });
              }
            }}
          >
            {t("done")}
          </Button>
        </div>
      )}
      {step && step.kind !== "recovery" && (
        <form
          key={step.kind}
          ref={formRef}
          aria-labelledby={titleId}
          method="post"
          onSubmit={submit}
          className="max-w-md space-y-4"
        >
          {step.kind === "confirm" ? (
            <div className="space-y-2">
              <p className="text-muted-foreground text-sm">{t("scan")}</p>
              <QrCode value={step.uri} label={t("qrLabel")} size={180} />
              <p className="text-muted-foreground text-sm">{t("manualKey")}</p>
              <code className="block text-sm break-all">{step.key}</code>
            </div>
          ) : (
            <div className="space-y-1.5">
              <Label htmlFor={passwordId}>{t("currentPassword")}</Label>
              <Input
                id={passwordId}
                name="password"
                type="password"
                autoComplete="current-password"
                required
                disabled={busy}
              />
            </div>
          )}
          {step.kind !== "password" && (
            <MfaCodeField
              recovery={step.kind === "disable"}
              disabled={busy}
              errorId={error ? errorId : undefined}
            />
          )}
          {error && (
            <p id={errorId} role="alert" className="text-destructive-ink text-sm">
              {error}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={busy}>
              {t(
                step.kind === "password"
                  ? "continue"
                  : step.kind === "disable"
                    ? "disable"
                    : "verify",
              )}
            </Button>
            <Button type="button" variant="ghost" disabled={busy} onClick={close}>
              {t("cancel")}
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}
