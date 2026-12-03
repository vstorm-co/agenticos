"use client";

import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { ArrowRight, ChevronDown, ShieldCheck, Smartphone } from "lucide-react";
import { MfaCodeField } from "@/components/auth/mfa-code-field";
import { useBranding } from "@/components/branding/branding-provider";
import { QrCode } from "@/components/mobile/qr-code";
import { Button, Input, Label, NativeDisclosure, Skeleton } from "@/components/ui";
import { useMfaSettings } from "@/hooks/use-mfa-settings";
import { useAuthStore } from "@/stores";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import { cn } from "@/lib/utils";
import { RecoveryCodeActions } from "./recovery-code-actions";

/** How long one setup step waits for the server before it reports a timeout. */
export const MFA_STEP_DEADLINE_MS = 30_000;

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
  const scanInstructions = useRef<HTMLParagraphElement>(null);
  const recoveryHeading = useRef<HTMLHeadingElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const restoreTrigger = useRef(false);
  const currentStep = step?.kind;
  useEffect(() => {
    if (currentStep === "recovery") recoveryHeading.current?.focus();
    else if (currentStep === "confirm") scanInstructions.current?.focus();
    else if (currentStep) formRef.current?.querySelector("input")?.focus();
    else if (restoreTrigger.current) {
      restoreTrigger.current = false;
      trigger.current?.focus();
    }
  }, [currentStep]);

  if (!passwordSignInEnabled || status.data?.available === false) {
    return required || enrollmentOnly ? (
      <MfaSetupHint>{t("providerRequiredHint")}</MfaSetupHint>
    ) : null;
  }
  if ((required || enrollmentOnly) && status.data?.enabled && step?.kind !== "recovery") {
    return <MfaSetupHint>{t("verifyAgainHint")}</MfaSetupHint>;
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
    // A step stuck behind another session writer ends as an error to retry, not
    // a spinner: Verify replaces the session and waits on the same lock as Sign
    // out. The deadline ends only that wait; a Verify the server has received is
    // left to answer, because it spends the enrollment and sets new cookies.
    const deadline = AbortSignal.timeout(MFA_STEP_DEADLINE_MS);
    try {
      if (step.kind === "password") {
        const result = await enroll(password, deadline);
        setStep({
          kind: "confirm",
          handle: result.enrollment,
          uri: result.provisioning_uri,
          key: result.manual_key,
        });
      } else if (step.kind === "confirm") {
        setStep({ kind: "recovery", codes: await confirm(step.handle, code, deadline) });
      } else if (step.kind === "disable") {
        await disable(password, code, deadline);
        setStep(null);
      }
    } catch (failure) {
      const reason = failure instanceof ApiError ? failure.details?.reason : null;
      setError(
        deadline.aborted && failure === deadline.reason
          ? t("timedOut")
          : reason === "mfa_factor_locked" && step.kind === "disable"
            ? t("factorLocked", {
                factor:
                  failure instanceof ApiError && typeof failure.details?.factor === "string"
                    ? failure.details.factor
                    : "other",
              })
            : reason === "mfa_expired"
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
    restoreTrigger.current = true;
    setStep(null);
    setError("");
  }

  return (
    <section
      aria-labelledby={titleId}
      className={cn("space-y-5", !required && "bg-card rounded-2xl border p-4 sm:p-5")}
    >
      <div className="flex flex-wrap items-center gap-4">
        <div
          className={cn("flex min-w-0 flex-1 basis-52 items-start gap-3", required && "sr-only")}
        >
          <span className="bg-muted text-foreground/75 grid size-10 shrink-0 place-items-center rounded-xl">
            <Smartphone className="size-[19px]" aria-hidden />
          </span>
          <div className="space-y-1">
            <h2 id={titleId} className="text-sm font-semibold">
              {t("title")}
            </h2>
            <p className="text-muted-foreground text-sm">{t("description")}</p>
          </div>
        </div>
        {!step && status.data && (
          <Button
            type="button"
            ref={trigger}
            className={cn(
              "h-auto min-h-10 max-w-full whitespace-normal",
              required && "w-full justify-between text-start",
            )}
            variant={enrollmentOnly || required ? "default" : "outline"}
            onClick={() => setStep({ kind: enabled ? "disable" : "password" })}
          >
            {t(enabled ? "disable" : "enable")}
            {required && <ArrowRight className="size-4 rtl:rotate-180" aria-hidden />}
          </Button>
        )}
        {status.isPending && <Skeleton className={cn("h-9 w-44", required && "w-full")} />}
        {status.isError && (
          <Button type="button" variant="outline" onClick={() => void status.refetch()}>
            {t("retry")}
          </Button>
        )}
      </div>
      {step?.kind === "recovery" && (
        <div className="space-y-3">
          <h3 ref={recoveryHeading} tabIndex={-1} className="text-sm font-medium">
            {t("recoveryHeading")}
          </h3>
          <p className="text-muted-foreground text-sm">{t("recoveryHint")}</p>
          <ul className="bg-muted grid gap-x-6 gap-y-2 rounded-xl border p-4 font-mono text-sm sm:grid-cols-2">
            {step.codes.map((code) => (
              <li key={code} className="break-all">
                {code}
              </li>
            ))}
          </ul>
          <RecoveryCodeActions codes={step.codes} />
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
          className="space-y-4"
        >
          {step.kind === "confirm" ? (
            <div className="bg-muted/45 grid items-start gap-4 rounded-xl border p-4 min-[420px]:grid-cols-[auto_minmax(0,1fr)]">
              <div className="w-fit rounded-xl border bg-white p-1">
                <QrCode value={step.uri} label={t("qrLabel")} size={152} />
              </div>
              <div className="min-w-0 space-y-3 pt-1">
                <p
                  ref={scanInstructions}
                  tabIndex={-1}
                  className="text-sm leading-relaxed font-medium"
                >
                  {t("scan")}
                </p>
                <NativeDisclosure className="group text-sm">
                  <summary className="text-muted-foreground hover:text-foreground flex cursor-pointer items-start gap-1.5 font-medium">
                    <ChevronDown className="size-4 shrink-0 group-open:rotate-180" aria-hidden />
                    {t("manualKey")}
                  </summary>
                  <code className="bg-card mt-2 block rounded-lg border p-2.5 text-xs break-all">
                    {step.key}
                  </code>
                </NativeDisclosure>
              </div>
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
                aria-invalid={step.kind === "password" && Boolean(error)}
                aria-describedby={step.kind === "password" && error ? errorId : undefined}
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

function MfaSetupHint({ children }: { children: string }) {
  return (
    <div className="bg-muted/50 text-muted-foreground flex items-start gap-3 rounded-xl border p-4 text-sm leading-relaxed">
      <ShieldCheck className="text-foreground/70 mt-0.5 size-4 shrink-0" aria-hidden />
      <p>{children}</p>
    </div>
  );
}
