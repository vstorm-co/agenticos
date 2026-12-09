"use client";

import { useState } from "react";
import { CalendarClock } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { Badge, Button } from "@/components/ui";
import type { PlannedPause } from "@/lib/housekeeping-api";
import { KeepDialog } from "./keep-dialog";

function useDay() {
  const locale = useLocale();
  const format = new Intl.DateTimeFormat(locale, { dateStyle: "medium" });
  return (iso: string) => format.format(new Date(iso));
}

/**
 * The day housekeeping will pause the resource, with Keep it and, where the row
 * may pause it, Pause now. Keeping it closes the suggestion and with it the pause.
 */
export function PlannedPauseNotice({
  pause,
  onPauseNow,
}: {
  pause: PlannedPause;
  onPauseNow?: () => void;
}) {
  const t = useTranslations("housekeeping.autoPause");
  const th = useTranslations("housekeeping");
  const day = useDay();
  const [keeping, setKeeping] = useState(false);
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs" data-testid="planned-pause">
      <CalendarClock aria-hidden className="text-warning h-3.5 w-3.5" />
      <span>{t("planned", { date: day(pause.due_at) })}</span>
      <Button variant="outline" size="sm" className="h-7" onClick={() => setKeeping(true)}>
        {th("actions.keep")}
      </Button>
      {onPauseNow && (
        <Button variant="outline" size="sm" className="h-7" onClick={onPauseNow}>
          {t("pauseNow")}
        </Button>
      )}
      {keeping && (
        <KeepDialog
          resourceType={pause.resource_type}
          resourceId={pause.resource_id}
          onClose={() => setKeeping(false)}
        />
      )}
    </div>
  );
}

/** Says the resource was paused by housekeeping, and on which day. */
export function PausedByHousekeeping({ at }: { at: string }) {
  const t = useTranslations("housekeeping.autoPause");
  const day = useDay();
  return <Badge variant="secondary">{t("pausedBy", { date: day(at) })}</Badge>;
}
