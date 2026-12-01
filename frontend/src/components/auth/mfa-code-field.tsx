"use client";

import { useId } from "react";
import { useTranslations } from "next-intl";
import { Input, Label } from "@/components/ui";

export function MfaCodeField({
  recovery = false,
  disabled,
  errorId,
}: {
  recovery?: boolean;
  disabled: boolean;
  errorId?: string;
}) {
  const id = useId();
  const t = useTranslations("auth.mfa");
  return (
    <div className="space-y-1.5 text-start">
      <Label htmlFor={id}>{t(recovery ? "codeOrRecovery" : "code")}</Label>
      <Input
        id={id}
        name="code"
        type="text"
        inputMode={recovery ? "text" : "numeric"}
        autoComplete="one-time-code"
        autoCorrect="off"
        autoCapitalize="none"
        spellCheck={false}
        pattern={recovery ? undefined : "[0-9]{6}"}
        minLength={6}
        maxLength={recovery ? 36 : 6}
        required
        disabled={disabled}
        aria-invalid={Boolean(errorId)}
        aria-describedby={errorId}
      />
    </div>
  );
}
