"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  FormField,
  Input,
} from "@/components/ui";
import { useAuth } from "@/hooks/use-auth";
import { apiClient } from "@/lib/api-client";
import { fieldProblems } from "@/lib/api-error";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import { useStepUpStore, type StepUpMethod } from "@/stores";

/**
 * Signs this session out for the person to sign in again, and brings them back to
 * the page that asked, where they make the change once more; mounted only when asked.
 */
function SignInAgain({ onLeave }: { onLeave: () => void }) {
  const t = useTranslations("stepUp");
  const { logout } = useAuth();
  return (
    <Button
      onClick={() => {
        onLeave();
        void logout(`${window.location.pathname}${window.location.search}`);
      }}
    >
      {t("signInAgain")}
    </Button>
  );
}

/**
 * Asks the person to confirm it is them before a sensitive action goes through.
 *
 * Opened by the API client when an action - changing the email address, inviting
 * people, issuing an API key, connecting an application, handing over or deleting
 * an organization - is refused because the session signed in a while ago. An
 * account with a password types it again here and the action is sent once more;
 * one without signs in again.
 */
export function StepUpDialog() {
  const method = useStepUpStore((state) => state.method);
  const requestId = useStepUpStore((state) => state.requestId);
  return <StepUpPrompt key={requestId ?? "closed"} method={method} requestId={requestId} />;
}

/** Local password and pending HTTP state live for one confirmation prompt only. */
function StepUpPrompt({
  method,
  requestId,
}: {
  method: StepUpMethod | null;
  requestId: number | null;
}) {
  const t = useTranslations("stepUp");
  const settle = useStepUpStore((state) => state.settle);
  const [password, setPassword] = useState("");
  const [problem, setProblem] = useState<"wrong" | "failed" | null>(null);
  const [busy, setBusy] = useState(false);

  function close(confirmed: boolean) {
    setPassword("");
    setProblem(null);
    if (requestId !== null) settle(confirmed, requestId);
  }

  async function confirm() {
    if (busy || password === "") return;
    setBusy(true);
    setProblem(null);
    try {
      await apiClient.post("/auth/step-up", { password });
      close(true);
    } catch (error) {
      setProblem(fieldProblems(error).some((p) => p.field === "password") ? "wrong" : "failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={method !== null} onOpenChange={(open) => !open && close(false)}>
      <DialogContent className={DIALOG_CONFIRM}>
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription>
            {method === "sign_in" ? t("signInDescription") : t("passwordDescription")}
          </DialogDescription>
        </DialogHeader>
        {method === "password" && (
          <form
            id="step-up"
            onSubmit={(event) => {
              event.preventDefault();
              void confirm();
            }}
          >
            <FormField
              label={t("password")}
              htmlFor="step-up-password"
              error={problem === "wrong" ? t("wrongPassword") : undefined}
            >
              <Input
                id="step-up-password"
                type="password"
                autoComplete="current-password"
                disabled={busy}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
            </FormField>
            {problem === "failed" && (
              <p role="alert" className="text-destructive-ink mt-2 text-sm">
                {t("failed")}
              </p>
            )}
          </form>
        )}
        <DialogFooter>
          <Button variant="outline" disabled={busy} onClick={() => close(false)}>
            {t("cancel")}
          </Button>
          {method === "sign_in" ? (
            <SignInAgain onLeave={() => close(false)} />
          ) : (
            <Button type="submit" form="step-up" loading={busy} disabled={password === ""}>
              {t("confirm")}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
