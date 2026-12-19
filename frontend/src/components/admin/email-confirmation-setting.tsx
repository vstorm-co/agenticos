"use client";

import { useTranslations } from "next-intl";

import { SettingsRow } from "@/components/settings/settings-section";
import { Switch } from "@/components/ui";

export interface EmailConfirmationSettingProps {
  /** The draft's `email_confirmation_required`. */
  checked: boolean;
  disabled: boolean;
  onChange: (required: boolean) => void;
  /** Why the server refused the last save of this field, if it did. */
  refusal?: string;
}

/** Whether an account must confirm its email address before it can sign in. */
export function EmailConfirmationSetting({
  checked,
  disabled,
  onChange,
  refusal,
}: EmailConfirmationSettingProps) {
  const t = useTranslations("pages.admin");
  return (
    <SettingsRow
      htmlFor="email-confirmation-required"
      label={t("emailConfirmationRequired")}
      description={t("emailConfirmationRequiredHint")}
      descriptionId="email-confirmation-required-hint"
      control={
        <Switch
          id="email-confirmation-required"
          checked={checked}
          onCheckedChange={onChange}
          disabled={disabled}
          aria-describedby="email-confirmation-required-hint"
          aria-invalid={refusal !== undefined}
        />
      }
    >
      {refusal !== undefined && (
        <p role="alert" className="text-destructive-ink text-xs">
          {refusal}
        </p>
      )}
    </SettingsRow>
  );
}
