"use client";

import { useId, useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { ArrowLeft } from "lucide-react";

import { usePublicConfig } from "@/components/public-config/public-config-provider";
import { Button, Input, Label } from "@/components/ui";
import { AUTH_FIELD } from "@/components/auth/auth-field";
import { useAuth } from "@/hooks";
import { ApiError } from "@/lib/api-client";
import { credentialsRejected, getErrorMessage, isTimeout } from "@/lib/api-error";
import { invitationFlowFrom } from "@/lib/invitation-links";
import { useRejectedFieldMotion } from "@/hooks/use-rejected-field-motion";

const LABEL = "text-foreground text-[13px] font-medium";

/**
 * Signing in with a company directory (LDAP) account.
 *
 * A username rather than an email address: the directory binds with the
 * account's own name, and refusing `jdoe` for not looking like an address would
 * refuse the one thing the directory accepts. The account is created on its first
 * sign-in, so an invitee's staged invitation rides along, named by the flow in
 * `returnTo` the way the provider buttons name it.
 */
export function DirectoryLoginForm({
  onBack,
  backLabel,
}: {
  onBack: () => void;
  backLabel?: string;
}) {
  const t = useTranslations("auth");
  const tErrors = useTranslations("errors");
  const { ldapDisplayName } = usePublicConfig();
  const { loginWithDirectory } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [rejectedAttempts, setRejectedAttempts] = useState(0);
  const passwordRef = useRejectedFieldMotion(rejectedAttempts);
  const errorId = useId();

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsLoading(true);
    setError("");
    try {
      // Read off the URL at submit time, as the password form does.
      const returnTo = new URLSearchParams(window.location.search).get("returnTo");
      await loginWithDirectory({ username, password }, returnTo, invitationFlowFrom(returnTo));
      toast.success(t("loginSuccess"));
    } catch (err) {
      if (credentialsRejected(err)) setRejectedAttempts((count) => count + 1);
      else setRejectedAttempts(0);
      const message =
        err instanceof ApiError
          ? getErrorMessage(err, tErrors)
          : isTimeout(err)
            ? t("loginTimedOut")
            : t("loginFailedPleaseTry");
      setError(message);
      toast.error(message);
      setIsLoading(false);
    }
  };

  return (
    <form method="post" onSubmit={handleSubmit} className="space-y-3">
      <p className="text-foreground text-sm font-medium">
        {t("directorySignIn", { provider: ldapDisplayName })}
      </p>

      <div className="space-y-1.5">
        <Label htmlFor="directory-username" className={LABEL}>
          {t("directoryUsername", { provider: ldapDisplayName })}
        </Label>
        <Input
          id="directory-username"
          name="username"
          type="text"
          value={username}
          onChange={(e) => {
            setUsername(e.target.value);
            setRejectedAttempts(0);
          }}
          required
          disabled={isLoading}
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          className={AUTH_FIELD}
        />
      </div>

      <div className="space-y-1.5">
        <Label htmlFor="directory-password" className={LABEL}>
          {t("password")}
        </Label>
        <Input
          id="directory-password"
          name="password"
          ref={passwordRef}
          aria-invalid={rejectedAttempts > 0 && Boolean(error)}
          aria-describedby={error ? errorId : undefined}
          type="password"
          value={password}
          onChange={(e) => {
            setPassword(e.target.value);
            setRejectedAttempts(0);
          }}
          required
          disabled={isLoading}
          autoComplete="current-password"
          className={AUTH_FIELD}
        />
      </div>

      {error && (
        <p
          id={errorId}
          role="alert"
          className="border-destructive/35 bg-destructive/[0.07] text-foreground rounded-lg border px-3 py-2 text-sm"
        >
          {error}
        </p>
      )}

      <Button type="submit" disabled={isLoading} className="mt-1 w-full md:h-9">
        {isLoading ? t("loggingIn") : t("login")}
      </Button>

      <button
        type="button"
        onClick={onBack}
        className="text-foreground/65 hover:text-foreground inline-flex items-center gap-1.5 text-sm font-medium underline-offset-4 hover:underline"
      >
        <ArrowLeft className="h-3.5 w-3.5" aria-hidden />
        {backLabel ?? t("useEmailInstead")}
      </button>
    </form>
  );
}
