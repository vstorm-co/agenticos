"use client";

import { useId } from "react";
import { useTranslations } from "next-intl";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui";
import { InheritedSwitch } from "./inherited-switch";
import { SettingsRow } from "./settings-section";
import type {
  OnboardingReminderOptions,
  OnboardingReminderOverrides,
} from "@/lib/console-experience-api";

export function OnboardingReminderControls({
  value,
  defaults = { enabled: true, snooze_days: 1 },
  available = true,
  disabled = false,
  className,
  onChange,
}: {
  value: OnboardingReminderOverrides | null | undefined;
  defaults?: OnboardingReminderOptions;
  available?: boolean;
  disabled?: boolean;
  className?: string;
  onChange: (changes: OnboardingReminderOverrides) => void;
}) {
  const t = useTranslations("consoleExperience");
  const id = useId();
  return (
    <div className={className}>
      {!available && (
        <SettingsRow>
          <p className="text-muted-foreground text-xs">{t("unavailable")}</p>
        </SettingsRow>
      )}
      <SettingsRow
        label={t("remindersEnabled")}
        htmlFor={`${id}-enabled`}
        control={
          <InheritedSwitch
            id={`${id}-enabled`}
            label={t("remindersEnabled")}
            override={value?.enabled}
            inherited={available && defaults.enabled}
            disabled={disabled || !available}
            onChange={(enabled) => onChange({ enabled })}
          />
        }
      />
      <SettingsRow
        label={t("remindersFrequency")}
        htmlFor={`${id}-days`}
        control={
          <Select
            value={value?.snooze_days == null ? "inherit" : String(value.snooze_days)}
            disabled={disabled || !available}
            onValueChange={(next) => {
              if (next === "inherit") onChange({ snooze_days: null });
              else if (next === "1" || next === "3" || next === "7")
                onChange({ snooze_days: next === "1" ? 1 : next === "3" ? 3 : 7 });
            }}
          >
            <SelectTrigger id={`${id}-days`} className="w-40 max-w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="inherit">
                {t("inheritDays", { count: defaults.snooze_days })}
              </SelectItem>
              {([1, 3, 7] as const).map((count) => (
                <SelectItem key={count} value={String(count)}>
                  {t("days", { count })}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        }
      />
    </div>
  );
}
