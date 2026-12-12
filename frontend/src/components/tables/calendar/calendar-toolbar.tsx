"use client";

import { ChevronLeft, ChevronRight, EyeOff } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { Button, Tabs, TabsList, TabsTrigger } from "@/components/ui";
import { fromDayKey } from "@/lib/calendar-dates";
import { cn } from "@/lib/utils";
import type { CalendarLayerRead, CalendarMode } from "@/types/tables";

const MODES: CalendarMode[] = ["month", "week", "day"];

/** What the range is called: "December 2026", "Sunday, December 13, 2026", or its first and last day. */
function rangeLabel(mode: CalendarMode, days: string[], anchor: Date, locale: string): string {
  if (mode === "month")
    return anchor.toLocaleDateString(locale, { month: "long", year: "numeric" });
  const first = fromDayKey(days[0] as string);
  if (mode === "day")
    return first.toLocaleDateString(locale, {
      weekday: "long",
      day: "numeric",
      month: "long",
      year: "numeric",
    });
  const last = fromDayKey(days[days.length - 1] as string);
  const format = new Intl.DateTimeFormat(locale, {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
  return format.formatRange(first, last);
}

/** Where the calendar is and how it reads: Today, back and forth, the mode, and its layers. */
export function CalendarToolbar({
  mode,
  days,
  anchor,
  onMode,
  onStep,
  onToday,
  layers,
  shownLayers,
  onToggleLayer,
}: {
  mode: CalendarMode;
  days: string[];
  anchor: Date;
  onMode: (mode: CalendarMode) => void;
  onStep: (step: -1 | 1) => void;
  onToday: () => void;
  layers: CalendarLayerRead[];
  shownLayers: ReadonlySet<string>;
  onToggleLayer: (key: string) => void;
}) {
  const t = useTranslations("tables.calendar");
  const locale = useLocale();
  const layerName = (layer: CalendarLayerRead) =>
    layer.kind === "my_tasks"
      ? t("layerMyTasks")
      : layer.kind === "agent_runs"
        ? t("layerAgentRuns")
        : layer.available
          ? layer.label
          : t("layerHidden");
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
        {rangeLabel(mode, days, anchor, locale)}
      </h2>
      <div className="flex flex-1 flex-wrap items-center justify-end gap-1.5">
        {layers.map((layer) => (
          <button
            key={layer.key}
            type="button"
            disabled={!layer.available}
            aria-pressed={layer.available && shownLayers.has(layer.key)}
            title={layer.available ? undefined : t("layerHiddenHint")}
            onClick={() => onToggleLayer(layer.key)}
            className={cn(
              "inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs",
              layer.available && shownLayers.has(layer.key)
                ? "bg-foreground text-background border-transparent"
                : "text-muted-foreground",
              !layer.available && "cursor-not-allowed border-dashed",
            )}
          >
            {!layer.available && <EyeOff className="size-3" aria-hidden />}
            {layerName(layer)}
          </button>
        ))}
        <Tabs value={mode} onValueChange={(next) => onMode(next as CalendarMode)}>
          <TabsList className="bg-foreground/[0.04] gap-1 rounded-lg p-1 shadow-none">
            {MODES.map((item) => (
              <TabsTrigger
                key={item}
                value={item}
                className="data-[state=active]:bg-card rounded-md border-0 px-2.5 py-1 text-xs data-[state=active]:shadow-sm"
              >
                {t(`mode.${item}`)}
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
      </div>
    </div>
  );
}
