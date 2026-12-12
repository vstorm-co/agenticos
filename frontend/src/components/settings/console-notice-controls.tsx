"use client";

import { useId } from "react";
import { useTranslations } from "next-intl";
import { SettingsRow } from "@/components/settings/settings-section";
import { Switch } from "@/components/ui";
import { InheritedSwitch } from "./inherited-switch";
import type { ConsoleNotices } from "@/lib/console-experience-api";

const FIELDS = ["desktop_install_prompt", "product_notices"] as const;

export function ConsoleNoticeControls({
  value,
  ceiling,
  disabled,
  mode,
  className,
  onChange,
}: {
  value: ConsoleNotices | undefined;
  ceiling?: ConsoleNotices;
  disabled: boolean;
  mode: "availability" | "preference";
  className?: string;
  onChange: (changes: ConsoleNotices) => void;
}) {
  const id = useId();
  const t = useTranslations("consoleExperience");
  return (
    <div className={className}>
      {FIELDS.map((field) => {
        const available = ceiling?.[field] !== false;
        return (
          <SettingsRow
            key={field}
            htmlFor={`${id}-${field}`}
            label={t(`presentation.${field}`)}
            description={t(`presentation.${field}Hint`)}
            descriptionId={`${id}-${field}-hint`}
            control={
              mode === "availability" ? (
                <Switch
                  id={`${id}-${field}`}
                  checked={value?.[field] !== false}
                  disabled={disabled || !available}
                  aria-describedby={`${id}-${field}-hint`}
                  onCheckedChange={(next) => onChange({ [field]: next })}
                />
              ) : (
                <InheritedSwitch
                  id={`${id}-${field}`}
                  label={t(`presentation.${field}`)}
                  override={value?.[field]}
                  inherited={available}
                  disabled={disabled || !available}
                  describedBy={`${id}-${field}-hint`}
                  onChange={(next) => onChange({ [field]: next })}
                />
              )
            }
          >
            {!available && (
              <p className="text-muted-foreground text-[13px]">{t("presentation.restricted")}</p>
            )}
          </SettingsRow>
        );
      })}
    </div>
  );
}
