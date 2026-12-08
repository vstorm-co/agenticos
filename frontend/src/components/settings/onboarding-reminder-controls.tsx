"use client";

import { useId } from "react";
import { useTranslations } from "next-intl";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui";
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
  onChange,
}: {
  value: OnboardingReminderOverrides | null | undefined;
  defaults?: OnboardingReminderOptions;
  available?: boolean;
  disabled?: boolean;
  onChange: (changes: OnboardingReminderOverrides) => void;
}) {
  const t = useTranslations("consoleExperience");
  const id = useId();
  return (
    <div>
      {!available && (
        <SettingsRow>
          <p className="text-muted-foreground text-xs">{t("unavailable")}</p>
        </SettingsRow>
      )}
      <SettingsRow
        label={t("remindersEnabled")}
        htmlFor={`${id}-enabled`}
        control={
          <Select
            value={value?.enabled == null ? "inherit" : value.enabled ? "show" : "hide"}
            disabled={disabled || !available}
            onValueChange={(next) =>
              onChange({ enabled: next === "inherit" ? null : next === "show" })
            }
          >
            <SelectTrigger id={`${id}-enabled`} className="w-56 max-w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="inherit">
                {t(defaults.enabled ? "inheritShown" : "inheritHidden")}
              </SelectItem>
              <SelectItem value="show">{t("show")}</SelectItem>
              <SelectItem value="hide">{t("hide")}</SelectItem>
            </SelectContent>
          </Select>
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
            <SelectTrigger id={`${id}-days`} className="w-56 max-w-full">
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
