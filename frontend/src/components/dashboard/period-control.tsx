"use client";

import { useState } from "react";
import { CalendarRange, Check, ChevronDown } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import {
  Button,
  DateRangePicker,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import {
  customPeriod,
  PERIOD_PRESETS,
  resolvePreset,
  type Period,
  type PeriodPreset,
} from "@/lib/dashboard/period";
import { ActionSheetHeader } from "@/components/ui/action-sheet";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { MENU_ROW, CONTROL_FOCUS } from "@/components/ui/control-styles";
import { cn } from "@/lib/utils";

import { SEGMENTED_CLASS, segment } from "./segmented";

/**
 * The time-window strip: the presets and the custom-range calendar, one shape
 * on every page that windows itself. Extracted from the dashboard's FilterRow
 * so the Activity page asks about time in the same vocabulary - one control,
 * one URL form, one set of labels.
 *
 * On a phone the six presets are a select beside the calendar button: as a
 * strip they ran past the screen's edge, cut mid-word at "Last 90 d", with
 * nothing to say the rest were a swipe away.
 */
export function PeriodControl({
  period,
  onChange,
  variant = "strip",
}: {
  period: Period;
  onChange: (period: Period) => void;
  /**
   * `menu` is one button naming the window, opening the presets and the
   * calendar - for the dashboard, which reads cleaner without a strip of seven
   * choices above every card.
   */
  variant?: "strip" | "menu";
}) {
  const t = useTranslations("dashboard");
  if (variant === "menu") return <PeriodMenu period={period} onChange={onChange} />;

  return (
    <>
      <div
        className={cn(SEGMENTED_CLASS, "max-sm:hidden")}
        role="group"
        aria-label={t("period.label")}
      >
        {PERIOD_PRESETS.map((preset: PeriodPreset) => (
          <button
            key={preset}
            type="button"
            aria-pressed={period.preset === preset}
            onClick={() => onChange(resolvePreset(preset))}
            className={segment(period.preset === preset)}
          >
            {t(`period.${preset}`)}
          </button>
        ))}
        <CustomRange period={period} onChange={onChange} />
      </div>

      <div className="flex min-w-0 items-center gap-2 sm:hidden">
        <Select
          value={period.preset === "custom" ? undefined : period.preset}
          onValueChange={(next) => {
            const preset = PERIOD_PRESETS.find((option) => option === next);
            if (preset) onChange(resolvePreset(preset));
          }}
        >
          <SelectTrigger size="sm" className="w-auto min-w-36" aria-label={t("period.label")}>
            <SelectValue placeholder={t("period.custom")} />
          </SelectTrigger>
          <SelectContent>
            {PERIOD_PRESETS.map((preset) => (
              <SelectItem key={preset} value={preset}>
                {t(`period.${preset}`)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <div className={SEGMENTED_CLASS}>
          <CustomRange period={period} onChange={onChange} />
        </div>
      </div>
    </>
  );
}

function CustomRange({ period, onChange }: { period: Period; onChange: (period: Period) => void }) {
  const t = useTranslations("dashboard");
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-pressed={period.preset === "custom"}
          className={segment(period.preset === "custom")}
        >
          <CalendarRange className="size-3.5" aria-hidden />
          {period.preset === "custom" ? `${period.from} – ${period.to}` : t("period.custom")}
        </button>
      </PopoverTrigger>
      {/* Bounded by the room the screen has: the two-month calendar is taller
          than what is left below the strip on a phone, and ran off its foot. */}
      <PopoverContent
        align="start"
        collisionPadding={8}
        className="max-h-[var(--radix-popover-content-available-height)] w-auto overflow-y-auto p-4"
      >
        <DateRangePicker
          value={period.preset === "custom" ? { from: period.from, to: period.to } : null}
          onChange={(range) => onChange(customPeriod(range.from, range.to))}
        />
      </PopoverContent>
    </Popover>
  );
}

function shortPeriod(period: Period, locale: string) {
  if (period.preset === "tm" || period.preset === "lm") {
    return new Intl.DateTimeFormat(locale, { month: "short", timeZone: "UTC" }).format(
      new Date(period.from),
    );
  }
  if (period.preset === "custom") {
    return new Intl.DateTimeFormat(locale, {
      month: "short",
      day: "numeric",
      timeZone: "UTC",
    }).formatRange(new Date(period.from), new Date(period.to));
  }
  return new Intl.NumberFormat(locale, {
    style: "unit",
    unit: "day",
    unitDisplay: "narrow",
  }).format(parseInt(period.preset, 10));
}

/** The window as one button; the presets and the calendar open from it. */
function PeriodMenu({ period, onChange }: { period: Period; onChange: (period: Period) => void }) {
  const t = useTranslations("dashboard");
  const common = useTranslations("common");
  const locale = useLocale();
  const phone = usePhoneLayout();
  const [page, setPage] = useState<"presets" | "calendar">("presets");
  const [open, setOpen] = useState(false);
  const picking = page === "calendar";
  const changeOpen = (next: boolean) => {
    // Keep the calendar in place through its exit animation.
    if (next) setPage("presets");
    setOpen(next);
  };
  const choose = (next: Period) => {
    onChange(next);
    setOpen(false);
  };
  const label =
    period.preset === "custom" ? `${period.from} – ${period.to}` : t(`period.${period.preset}`);

  const content = picking ? (
    <DateRangePicker
      className={phone ? "px-1" : "p-3"}
      singleMonth={phone}
      value={period.preset === "custom" ? period : null}
      onChange={({ from, to }) => choose(customPeriod(from, to))}
    />
  ) : (
    <div role="group" aria-label={t("period.label")} className="flex min-w-44 flex-col">
      {[...PERIOD_PRESETS, "custom" as const].map((preset) => (
        <button
          key={preset}
          type="button"
          aria-pressed={period.preset === preset}
          onClick={() =>
            preset === "custom" ? setPage("calendar") : choose(resolvePreset(preset))
          }
          className={cn(
            CONTROL_FOCUS,
            MENU_ROW,
            "hover:bg-accent justify-between text-left",
            phone && "aria-pressed:bg-control min-h-11 px-3 text-sm",
          )}
        >
          {t(`period.${preset}`)}
          {period.preset === preset && <Check className="size-3.5" aria-hidden />}
        </button>
      ))}
    </div>
  );

  if (phone) {
    return (
      <>
        <Button
          variant="outline"
          size="sm"
          className="bg-control h-12 max-w-full shrink-0 gap-2 rounded-full px-4 tabular-nums shadow-md"
          aria-label={t("period.label")}
          aria-description={label}
          title={label}
          aria-expanded={open}
          aria-haspopup="dialog"
          onClick={() => changeOpen(true)}
        >
          <CalendarRange className="size-4" aria-hidden />
          <span className="truncate">
            {period.preset === "1d" ? label : shortPeriod(period, locale)}
          </span>
        </Button>
        <Sheet open={open} onOpenChange={changeOpen}>
          <SheetContent
            side="bottom"
            focusContent
            className="bg-background overflow-hidden rounded-t-3xl"
            onEscapeKeyDown={(event) => {
              if (picking) {
                event.preventDefault();
                setPage("presets");
              }
            }}
          >
            <ActionSheetHeader
              title={t(picking ? "period.custom" : "period.label")}
              closeLabel={common(picking ? "back" : "close")}
              onClose={picking ? () => setPage("presets") : () => setOpen(false)}
              back={picking}
            />
            <div key={page} className="min-h-0 overflow-y-auto overscroll-contain px-4 pb-4">
              {content}
            </div>
          </SheetContent>
        </Sheet>
      </>
    );
  }

  return (
    <Popover open={open} onOpenChange={changeOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          size="sm"
          className="group/period h-9 gap-2"
          aria-label={t("period.label")}
          title={label}
        >
          <CalendarRange className="size-3.5" aria-hidden />
          <span className="truncate">{label}</span>
          <ChevronDown
            className="text-muted-foreground size-3.5 transition-transform duration-[var(--duration-fast)] group-data-[state=open]/period:rotate-180 motion-reduce:transition-none"
            aria-hidden
          />
        </Button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        collisionPadding={8}
        className="max-h-[var(--radix-popover-content-available-height)] w-auto overflow-y-auto p-2"
      >
        {content}
      </PopoverContent>
    </Popover>
  );
}
