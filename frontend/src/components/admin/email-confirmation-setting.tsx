"use client";

import { useTranslations } from "next-intl";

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
    <div className="bg-background/50 rounded-xl p-4 sm:col-span-2">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="text-foreground text-sm font-medium">{t("emailConfirmationRequired")}</p>
          <p className="text-muted-foreground mt-0.5 text-xs">
            {t("emailConfirmationRequiredHint")}
          </p>
        </div>
        <Switch
          checked={checked}
          onCheckedChange={onChange}
          disabled={disabled}
          aria-label={t("emailConfirmationRequired")}
          aria-invalid={refusal !== undefined}
        />
      </div>
      {refusal !== undefined && (
        <p role="alert" className="text-destructive-ink mt-2 text-xs">
          {refusal}
        </p>
      )}
    </div>
  );
}
