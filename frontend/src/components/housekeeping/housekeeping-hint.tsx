"use client";

import { useEffect, useEffectEvent, useState } from "react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import { useConsoleExperience } from "@/hooks/use-console-experience";

/**
 * The one-time explanation of housekeeping suggestions. Once seen it is gone for
 * this member in this organization, on every device: the flag is kept with their
 * console preferences, not in the browser.
 */
export function useHousekeepingHint() {
  const { data, save } = useConsoleExperience();
  const preferences = data?.presentation?.preferences;
  return {
    visible: preferences !== undefined && preferences.housekeeping_hint_seen !== true,
    dismiss: () => save.mutate({ console: { housekeeping_hint_seen: true } }),
  };
}

/**
 * Shown on the first visit that draws it, and recorded as seen right away, so it
 * stays for that visit and not the next one. Got it takes it away at once.
 */
export function HousekeepingHint() {
  const t = useTranslations("housekeeping.banner");
  const hint = useHousekeepingHint();
  const [shown, setShown] = useState<"not_yet" | "showing" | "dismissed">("not_yet");
  if (shown === "not_yet" && hint.visible) setShown("showing");
  const markSeen = useEffectEvent(hint.dismiss);
  useEffect(() => {
    if (shown === "showing") markSeen();
  }, [shown]);
  if (shown !== "showing") return null;
  return (
    <p className="text-muted-foreground text-xs">
      {t("hint")}{" "}
      <Button
        variant="link"
        size="sm"
        className="h-auto p-0 text-xs"
        onClick={() => {
          setShown("dismissed");
          hint.dismiss();
        }}
      >
        {t("hintDismiss")}
      </Button>
    </p>
  );
}
