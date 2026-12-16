"use client";

import { useEffect, useEffectEvent, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import { useConsoleExperience } from "@/hooks/use-console-experience";
import { useTenantId } from "@/hooks/use-organizations";
import { getHousekeepingSettings } from "@/lib/housekeeping-api";
import { qk } from "@/lib/query-keys";

/**
 * Whether housekeeping pauses or revokes anything on its own: true when either
 * automatic action is switched on, or when the settings could not be read; undefined
 * while they load.
 */
function useActsOnItsOwn(needed: boolean): boolean | undefined {
  const orgId = useTenantId();
  const { data, error } = useQuery({
    queryKey: qk.organizations.housekeeping(orgId ?? ""),
    queryFn: getHousekeepingSettings,
    enabled: needed && orgId !== null,
  });
  if (error) return true;
  if (data === undefined) return undefined;
  return data.auto_pause.enabled || data.key_auto_revoke_policy.enabled;
}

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
 * stays for that visit and not the next one. Got it takes it away at once. It only
 * promises that nothing changes on its own while both automatic actions are off.
 */
export function HousekeepingHint() {
  const t = useTranslations("housekeeping.banner");
  const hint = useHousekeepingHint();
  const automatic = useActsOnItsOwn(hint.visible);
  const [shown, setShown] = useState<"not_yet" | "showing" | "dismissed">("not_yet");
  if (shown === "not_yet" && hint.visible && automatic !== undefined) setShown("showing");
  const markSeen = useEffectEvent(hint.dismiss);
  useEffect(() => {
    if (shown === "showing") markSeen();
  }, [shown]);
  if (shown !== "showing") return null;
  return (
    <p className="text-muted-foreground text-xs">
      {t(automatic === false ? "hint" : "hintAutomatic")}{" "}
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
