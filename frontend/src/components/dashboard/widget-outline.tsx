import type { CSSProperties } from "react";

import type { CardShape } from "@/lib/dashboard/next-steps";
import { cn } from "@/lib/utils";

const FILL = "bg-foreground/[0.07]";
const WIDTHS = ["62%", "44%", "54%", "36%", "48%", "40%"];
const HEIGHTS = [22, 34, 28, 46, 40, 58, 50, 68, 60, 80, 72, 92];
/** How far each row down has faded, so an outline ends rather than stops. */
const FADE = [1, 0.7, 0.42, 0.2, 0.1, 0.05];

const bar = (width: string): CSSProperties => ({ width });

/**
 * The shape of a card's content with nothing in it.
 *
 * One drawing for the three times a card has no data of its own: while it loads
 * (`pulse`), when it never had any, and under the few rows it does have
 * (`from` continues the fade below them). Always hidden from a screen reader.
 */
export function WidgetOutline({
  shape,
  rows = 4,
  from = 0,
  fade = true,
  className,
}: {
  shape: CardShape;
  rows?: number;
  from?: number;
  fade?: boolean;
  className?: string;
}) {
  const dim = (index: number): CSSProperties => ({
    opacity: fade ? (FADE[index + from] ?? 0.05) : 1,
  });
  const lines = Array.from({ length: rows }, (_, index) => index);

  if (shape === "bars") {
    return (
      <div aria-hidden className={cn("flex min-h-28 flex-1 items-end gap-1.5", className)}>
        {HEIGHTS.map((height, index) => (
          <span
            key={index}
            className={cn("flex-1 rounded-t", FILL)}
            style={{ height: `${height}%`, opacity: fade ? 0.3 + index / 16 : 1 }}
          />
        ))}
      </div>
    );
  }
  if (shape === "heat") {
    return (
      <div aria-hidden className={cn("grid grid-cols-[repeat(24,minmax(0,1fr))] gap-1", className)}>
        {Array.from({ length: 24 * 5 }, (_, index) => (
          <span
            key={index}
            className={cn("h-4 rounded-sm", FILL)}
            style={dim(Math.floor(index / 24))}
          />
        ))}
      </div>
    );
  }
  if (shape === "thumb") {
    return (
      <div
        aria-hidden
        className={cn("grid grid-cols-2 gap-3 @[40rem]/widget:grid-cols-3", className)}
      >
        {[0, 1, 2].map((index) => (
          <span
            key={index}
            className={cn("h-28 rounded-xl last:hidden @[40rem]/widget:last:block", FILL)}
            style={dim(index)}
          />
        ))}
      </div>
    );
  }
  if (shape === "split") {
    return (
      <div aria-hidden className={cn("space-y-4 pt-1", className)}>
        <span className={cn("block h-2 rounded-full", FILL)} />
        {lines.slice(0, 3).map((index) => (
          <span key={index} className="flex items-center gap-3" style={dim(index)}>
            <span className={cn("size-2 rounded-full", FILL)} />
            <span className={cn("h-3 rounded", FILL)} style={bar(WIDTHS[index] ?? "40%")} />
            <span className={cn("ms-auto h-3 w-8 rounded", FILL)} />
          </span>
        ))}
      </div>
    );
  }
  if (shape === "table") {
    return (
      <div aria-hidden className={cn("space-y-1", className)}>
        {lines.map((index) => (
          <span
            key={index}
            className="grid min-h-11 grid-cols-[2fr_1fr_1fr] items-center gap-6"
            style={dim(index)}
          >
            <span className={cn("h-3 rounded", FILL)} style={bar(WIDTHS[index] ?? "40%")} />
            <span className={cn("h-3 w-3/5 rounded", FILL)} />
            <span className={cn("ms-auto h-3 w-2/5 rounded", FILL)} />
          </span>
        ))}
      </div>
    );
  }
  const rank = shape === "rank";
  return (
    <div aria-hidden className={className}>
      {lines.map((index) => (
        <span
          key={index}
          className={cn("flex items-center gap-3", rank ? "min-h-[3.25rem]" : "min-h-14")}
          style={dim(index)}
        >
          <span className={cn("shrink-0 rounded-full", FILL, rank ? "size-7" : "size-8")} />
          <span className="min-w-0 flex-1 space-y-2">
            <span
              className={cn("block h-3 rounded", FILL)}
              style={bar(WIDTHS[(index + from) % WIDTHS.length] ?? "40%")}
            />
            {rank ? null : <span className={cn("block h-2.5 w-1/4 rounded", FILL)} />}
          </span>
          {rank ? <span className={cn("h-1.5 w-20 rounded-full", FILL)} /> : null}
        </span>
      ))}
    </div>
  );
}
