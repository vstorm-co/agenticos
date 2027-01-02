import { cn } from "@/lib/utils";

export interface StepBar {
  key: string;
  value: number;
  /** The whole bar in words: when it is and what it holds. */
  said: string;
}

/**
 * A period as a row of bars, the latest one in ink. Each bar says its own day and
 * amount on hover and to a screen reader, so it carries no axis.
 */
export function StepBars({
  label,
  bars,
  className,
}: {
  label: string;
  bars: readonly StepBar[];
  className?: string;
}) {
  const most = Math.max(...bars.map((bar) => bar.value));
  if (bars.length === 0 || most <= 0) return null;
  return (
    <ul aria-label={label} className={cn("flex h-24 items-end gap-1 sm:gap-1.5", className)}>
      {bars.map((bar, index) => (
        <li key={bar.key} title={bar.said} className="group flex h-full flex-1 items-end">
          <span className="sr-only">{bar.said}</span>
          <span
            aria-hidden
            style={{ height: `${Math.max(3, (bar.value / most) * 100)}%` }}
            className={cn(
              "w-full rounded-sm transition-colors",
              index === bars.length - 1
                ? "bg-foreground"
                : "bg-foreground/20 group-hover:bg-foreground/45",
            )}
          />
        </li>
      ))}
    </ul>
  );
}
