"use client";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui";
import { FAILED_MARK_CLASS, MARK_CLASS } from "@/lib/dashboard/system";
import { cn } from "@/lib/utils";

export interface DayBar {
  key: string;
  /** Printed under the axis for the first bar, the last and a few between. */
  label: string;
  value: number;
  /** The part of `value` that went wrong, stacked on top in red. */
  failed?: number;
  /** The bar in words, for its tooltip and for a screen reader. */
  said: string;
  /** Before anything ever ran: an outline, not a zero. */
  before?: boolean;
}

/** Up to four even steps from zero past the highest bar; whole ones for counts. */
export function axisTicks(peak: number, whole: boolean): number[] {
  if (peak <= 0) return [0, 1];
  const rough = peak / 4;
  const size = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((unit) => unit * size).find((unit) => unit >= rough) ?? rough;
  const even = whole ? Math.max(1, Math.ceil(step)) : step;
  return Array.from({ length: Math.ceil(peak / even) + 1 }, (_, index) => index * even);
}

/** The bars named under the axis: the first, the last and even steps between. */
function labelled(bars: DayBar[], most: number): DayBar[] {
  const count = Math.min(most, bars.length);
  if (count < 2) return bars.slice(0, 1);
  return Array.from(
    { length: count },
    (_, index) => bars[Math.round((index * (bars.length - 1)) / (count - 1))]!,
  );
}

/** The step of the axis that prints widest. */
function widest(ticks: number[], format: (value: number) => string): number {
  return ticks.reduce((held, tick) => (format(tick).length > format(held).length ? tick : held));
}

/**
 * Bars over time: grey, the last one in ink because it is still filling, what
 * failed in red on top.
 */
export function DayBars({
  bars,
  label,
  format,
  whole = true,
  className,
}: {
  bars: DayBar[];
  label: string;
  /** Prints a step of the axis; without it the bars stand alone. */
  format?: (value: number) => string;
  /** The values are counts, so the axis never shows a half. */
  whole?: boolean;
  className?: string;
}) {
  const ticks = axisTicks(Math.max(0, ...bars.map((bar) => bar.value)), whole);
  const top = ticks.at(-1) ?? 1;
  const ghost = ["42%", "26%", "54%", "34%", "46%"];
  return (
    <div className={cn("flex min-h-0 flex-col gap-2", className)}>
      <div className="flex min-h-0 flex-1 gap-3">
        {format ? (
          <div
            aria-hidden
            className="text-muted-foreground flex flex-col-reverse justify-between text-right text-xs leading-none tabular-nums"
          >
            {ticks.map((tick) => (
              <span key={tick}>{format(tick)}</span>
            ))}
          </div>
        ) : null}
        <div className="relative my-1.5 min-w-0 flex-1">
          {format
            ? ticks.map((tick) => (
                <span
                  key={tick}
                  aria-hidden
                  className="bg-foreground/[0.06] absolute inset-x-0 h-px"
                  style={{ bottom: `${(tick / top) * 100}%` }}
                />
              ))
            : null}
          <ul aria-label={label} className="absolute inset-0 flex items-end gap-0.5 sm:gap-1">
            {bars.map((bar, index) => {
              const failed = Math.min(bar.failed ?? 0, bar.value);
              if (bar.before && bar.value === 0) {
                return (
                  <li
                    key={bar.key}
                    aria-hidden
                    className="bg-foreground/[0.05] flex-1 rounded-t-sm"
                    style={{ height: ghost[index % ghost.length] }}
                  />
                );
              }
              return (
                <Tooltip key={bar.key}>
                  <TooltipTrigger asChild>
                    <li className="group/bar flex h-full flex-1 flex-col justify-end">
                      <span className="sr-only">{bar.said}</span>
                      {failed > 0 ? (
                        <span
                          aria-hidden
                          className={cn("mb-0.5 rounded-t-sm", FAILED_MARK_CLASS)}
                          style={{ height: `${(failed / top) * 100}%` }}
                        />
                      ) : null}
                      <span
                        aria-hidden
                        className={cn(
                          "min-h-0.5 rounded-t-sm transition-colors",
                          failed > 0 && "rounded-t-none",
                          index === bars.length - 1
                            ? "bg-foreground"
                            : cn(MARK_CLASS, "group-hover/bar:bg-foreground/80"),
                        )}
                        style={{ height: `${((bar.value - failed) / top) * 100}%` }}
                      />
                    </li>
                  </TooltipTrigger>
                  <TooltipContent side="top">{bar.said}</TooltipContent>
                </Tooltip>
              );
            })}
          </ul>
        </div>
      </div>
      <div className="flex gap-3" aria-hidden>
        {/* As wide as the axis, so a date stands under its own bar. */}
        {format ? (
          <span className="invisible h-0 text-xs tabular-nums">
            {format(widest(ticks, format))}
          </span>
        ) : null}
        <p className="text-muted-foreground flex min-w-0 flex-1 justify-between gap-2 text-xs">
          {labelled(bars, format ? 5 : 2).map((bar, index, shown) => (
            <span
              key={bar.key}
              className={cn(
                "whitespace-nowrap",
                index % 2 === 1 && shown.length > 2 && "@max-md/widget:hidden",
              )}
            >
              {bar.label}
            </span>
          ))}
        </p>
      </div>
    </div>
  );
}
