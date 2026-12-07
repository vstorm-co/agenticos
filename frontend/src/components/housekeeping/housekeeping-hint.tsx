"use client";

import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import { useConsoleExperience } from "@/hooks/use-console-experience";

/**
 * The one-time explanation of housekeeping suggestions. Once dismissed it is gone
 * for this member in this organization, on every device: the flag is kept with
 * their console preferences, not in the browser.
 */
export function useHousekeepingHint() {
  const { data, save } = useConsoleExperience();
  const preferences = data?.presentation?.preferences;
  return {
    visible: preferences !== undefined && preferences.housekeeping_hint_seen !== true,
    dismiss: () => save.mutate({ console: { housekeeping_hint_seen: true } }),
  };
}

export function HousekeepingHint() {
  const t = useTranslations("housekeeping.banner");
  const hint = useHousekeepingHint();
  if (!hint.visible) return null;
  return (
    <p className="text-muted-foreground text-xs">
      {t("hint")}{" "}
      <Button variant="link" size="sm" className="h-auto p-0 text-xs" onClick={hint.dismiss}>
        {t("hintDismiss")}
      </Button>
    </p>
  );
}
