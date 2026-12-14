"use client";

import { ChevronLeft, ChevronRight } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { Button, Tabs, TabsList, TabsTrigger } from "@/components/ui";
import { fromDayKey } from "@/lib/calendar-dates";
import { windowDays, type TimelineWindow } from "@/lib/timeline-scale";
import type { TimelineScale } from "@/types/tables";

const SCALES: TimelineScale[] = ["week", "month", "quarter"];

/** Where the timeline is and how far it reads: Today, back and forth, and the scale. */
export function TimelineToolbar({
  scale,
  window,
  onScale,
  onStep,
  onToday,
}: {
  scale: TimelineScale;
  window: TimelineWindow;
  onScale: (scale: TimelineScale) => void;
  onStep: (step: -1 | 1) => void;
  onToday: () => void;
}) {
  const t = useTranslations("tables.timeline");
  const locale = useLocale();
  const days = windowDays(window);
  const range = new Intl.DateTimeFormat(locale, { month: "short", year: "numeric" }).formatRange(
    fromDayKey(days[0] as string),
    fromDayKey(days[days.length - 1] as string),
  );
  return (
    <div className="flex flex-wrap items-center gap-2 border-b px-3 py-2 sm:px-5">
      <Button variant="outline" size="sm" onClick={onToday}>
        {t("today")}
      </Button>
      <div className="flex items-center">
        <Button variant="ghost" size="icon" aria-label={t("previous")} onClick={() => onStep(-1)}>
          <ChevronLeft className="size-4" aria-hidden />
        </Button>
        <Button variant="ghost" size="icon" aria-label={t("next")} onClick={() => onStep(1)}>
          <ChevronRight className="size-4" aria-hidden />
        </Button>
      </div>
      <h2 className="text-sm font-semibold tracking-tight" aria-live="polite">
        {range}
      </h2>
      <Tabs
        className="ml-auto"
        value={scale}
        onValueChange={(next) => onScale(next as TimelineScale)}
      >
        <TabsList className="bg-foreground/[0.04] gap-1 rounded-lg p-1 shadow-none">
          {SCALES.map((item) => (
            <TabsTrigger
              key={item}
              value={item}
              className="data-[state=active]:bg-card rounded-md border-0 px-2.5 py-1 text-xs data-[state=active]:shadow-sm"
            >
              {t(`scale.${item}`)}
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>
    </div>
  );
}
