"use client";

import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import dynamic from "next/dynamic";
import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";

import { Card, CardContent } from "@/components/ui/card";
import { cn } from "@/lib/utils";

// The sparkline is the only part that needs recharts, so it loads on demand -
// a page rendering figures without one never pays for the library.
const FigureSpark = dynamic(() => import("./figure-spark").then((m) => m.FigureSpark), {
  ssr: false,
  loading: () => <div className="h-full w-full" />,
});

export interface FigureProps {
  /** The small line above the number. Omitted when the card's title says it. */
  label?: string;
  /**
   * The number. A node, not a string, because a figure that can be reached is
   * worth more than one that cannot - the p95 links to the runs behind it.
   */
  value: ReactNode;
  /** The unit beside it - "runs", "of 23 members". Never baked into `value`. */
  unit?: string;
  /** A `<DeltaChip>`, when the window has a predecessor to compare against. */
  delta?: ReactNode;
  caption?: ReactNode;
  /** A caption that says the figure could not be read, rather than describing it. */
  captionTone?: "muted" | "destructive";
  /** Recent points, drawn as a trend hint under the number. */
  spark?: number[];
  /** Names and value formatting for inspecting an individual timeline bucket. */
  sparkLabels?: string[];
  sparkFormat?: (value: number) => string;
  /**
   * A share from 0 to 1, drawn as a bar along the foot of the figure - for the
   * figure that is a part of a whole and has no series behind it. Takes the
   * sparkline's place, so it is ignored beside one.
   */
  meter?: number;
  /** `lg` is for the one figure a view leads with. */
  size?: "md" | "lg";
  /**
   * Wrap a long label rather than cut it. For a row of narrow tiles on a phone,
   * where "Answers rated down" does not fit one line and a cut label is a number
   * nobody can name.
   */
  wrapLabel?: boolean;
  /**
   * The colour this measure is drawn in - a dot by its label, its sparkline,
   * its meter. A row of figures gives each its own, so runs, spend and people
   * are told apart before they are read; one figure alone takes the chart ink.
   */
  tone?: FigureTone;
  className?: string;
}

/** The measure colours, one per series of the categorical ramp. */
export type FigureTone = "indigo" | "teal" | "amber" | "rose" | "violet";

const TONE_INK: Record<FigureTone, string> = {
  indigo: "var(--series-1)",
  teal: "var(--series-2)",
  amber: "var(--series-3)",
  rose: "var(--series-4)",
  violet: "var(--series-5)",
};

/**
 * One figure, drawn the one way this product draws a figure.
 *
 * There were three: `StatCard` on Admin (with a delta and a sparkline nothing
 * on the dashboard used), `Metric` on the dashboard, and a private `Figure`
 * inside `ActivityFigures`. The same number changed typeface between a card and
 * the page its "see all" pointed at.
 *
 * The number is **sans, semibold, with the font's own figures** - deliberately
 * not `tabular-nums` and not the mono face both predecessors used. Equal-width
 * digits are for columns that align vertically (a table row, an axis tick); on
 * a large standalone number they make `121` look loose, and a mono face on a
 * headline reads as decoration rather than as data.
 */
export function Figure({
  label,
  value,
  unit,
  delta,
  caption,
  captionTone = "muted",
  spark,
  sparkLabels,
  sparkFormat,
  meter,
  size = "md",
  wrapLabel = false,
  tone,
  className,
}: FigureProps) {
  const ink = tone === undefined ? "var(--color-chart)" : TONE_INK[tone];
  return (
    <div className={cn("flex min-w-0 flex-col", className)}>
      {label ? (
        <p
          className={cn(
            "text-muted-foreground flex min-w-0 gap-2 text-xs leading-relaxed",
            wrapLabel ? "items-start" : "items-center",
          )}
          title={label}
        >
          {tone && (
            <span
              aria-hidden
              className={cn("size-2 shrink-0 rounded-full", wrapLabel && "mt-1.5")}
              style={{ background: ink }}
            />
          )}
          <span className={wrapLabel ? "min-w-0 wrap-anywhere" : "truncate"}>{label}</span>
        </p>
      ) : null}
      <div className="mt-1 flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span
          className={cn(
            "text-foreground font-semibold tracking-tight",
            size === "lg" ? "text-4xl" : "text-2xl",
          )}
        >
          {value}
        </span>
        {unit ? <span className="text-muted-foreground text-xs">{unit}</span> : null}
        {delta}
      </div>
      {caption ? (
        <p
          className={cn(
            "mt-1 text-xs",
            captionTone === "destructive" ? "text-destructive-ink" : "text-muted-foreground",
          )}
        >
          {caption}
        </p>
      ) : null}
      {spark && spark.length >= 2 ? (
        // Grows into whatever the tile has left, which does two jobs. In a row
        // of tiles only some carry a caption, so a sparkline that simply
        // followed the text started a line lower on those and the four series
        // read against four different baselines - the thing a row of
        // sparklines exists to let you compare. And in a card taller than its
        // numbers the series becomes a chart rather than a 36px line floating
        // above an inch of nothing.
        <div data-figure-spark className="min-h-9 w-full flex-1 pt-3">
          <FigureSpark
            spark={spark}
            color={ink}
            labels={sparkLabels}
            formatValue={sparkFormat}
            name={label}
          />
        </div>
      ) : meter !== undefined ? (
        // At the foot, where a sparkline's baseline would be, so a row of
        // figures still ends on one line whether each carries a series or not.
        <div className="mt-auto pt-3">
          <div className="bg-track h-1.5 w-full overflow-hidden rounded-full">
            <div
              className="h-full w-full origin-left rounded-full transition-transform duration-500"
              style={{
                transform: `scaleX(${Math.min(Math.max(meter, 0), 1)})`,
                background: ink,
              }}
            />
          </div>
        </div>
      ) : null}
    </div>
  );
}

/**
 * The change against the previous window of the same length.
 *
 * `rising` says which direction is the good one, because it is not the same
 * question on every card: more runs is adoption, more spend is a bill. The
 * caller answers it; the chip only paints. Zero is neither, and takes the
 * neutral dash rather than being rounded into whichever tone `>= 0` means. A
 * change that cannot be judged - a difference inside the noise - is `neutral`
 * whichever way it points.
 */
export function DeltaChip({
  delta,
  label,
  rising = "good",
  percent = true,
}: {
  delta: number;
  /** What the comparison is against, already translated ("vs the last 30 days"). */
  label?: string;
  rising?: "good" | "bad" | "neutral";
  /** A difference in percent; a count otherwise ("3 more answers"). */
  percent?: boolean;
}) {
  const good = delta > 0 ? rising === "good" : rising === "bad";
  const tone =
    delta === 0 || rising === "neutral"
      ? "text-muted-foreground"
      : good
        ? "text-success"
        : "text-destructive";
  const Arrow = delta === 0 ? Minus : delta > 0 ? ArrowUpRight : ArrowDownRight;
  return (
    <span className="inline-flex items-baseline gap-1 text-xs">
      <span className={cn("inline-flex items-center gap-0.5 font-medium", tone)}>
        <Arrow className="size-3" aria-hidden />
        {/* A count keeps its sign, so the number says its direction without the arrow. */}
        {percent ? `${Math.abs(delta)}%` : `${delta > 0 ? "+" : ""}${delta}`}
      </span>
      {label && <span className="text-muted-foreground">{label}</span>}
    </span>
  );
}

/**
 * A {@link Figure} that is the whole card - the shape Admin's counters and
 * Activity's three figures take, where nothing else shares the surface.
 */
export function FigureCard({
  icon: Icon,
  className,
  ...figure
}: FigureProps & { icon?: LucideIcon }) {
  return (
    <Card className={className}>
      <CardContent className="p-6">
        {Icon ? (
          <div className="flex items-start justify-between gap-2">
            <Figure {...figure} />
            <Icon className="text-muted-foreground mt-0.5 size-4 shrink-0" aria-hidden />
          </div>
        ) : (
          <Figure {...figure} />
        )}
      </CardContent>
    </Card>
  );
}
