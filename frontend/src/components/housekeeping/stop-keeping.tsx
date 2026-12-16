"use client";

import { type ReactNode, useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import type { HousekeepingKeep } from "@/lib/housekeeping-api";

type Keep = Pick<HousekeepingKeep, "id" | "pause_returns_on">;

/**
 * Withdraws a keep, first asking when withdrawing it brings back a pause it called off,
 * and naming that pause's date. `confirm` is the dialog, rendered beside the control.
 */
export function useStopKeeping(stop: (keep: Keep) => void | Promise<void>): {
  request: (keep: Keep) => void;
  confirm: ReactNode;
} {
  const t = useTranslations("housekeeping.kept");
  const locale = useLocale();
  const [asking, setAsking] = useState<Keep | null>(null);
  const returns = asking?.pause_returns_on;
  return {
    request: (keep) => (keep.pause_returns_on ? setAsking(keep) : void stop(keep)),
    confirm: (
      <ConfirmDialog
        open={asking !== null}
        onOpenChange={(open) => !open && setAsking(null)}
        title={t("confirmTitle")}
        description={
          returns
            ? t("confirmPause", {
                date: new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(
                  new Date(returns),
                ),
              })
            : undefined
        }
        confirmLabel={t("stop")}
        onConfirm={async () => {
          const keep = asking;
          setAsking(null);
          if (keep) await stop(keep);
        }}
      />
    ),
  };
}
