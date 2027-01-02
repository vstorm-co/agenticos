import { cn } from "@/lib/utils";

/**
 * A share of something as a thin bar: a budget, a vote, how much of a list is done.
 *
 * Decoration beside a printed number unless it is given a `label`, and then a meter
 * a screen reader can read.
 */
export function Meter({
  share,
  label,
  fill = "bg-foreground/60",
  className,
}: {
  /** 0 to 1; anything past either end is drawn at that end. */
  share: number;
  label?: string;
  /** The filled part's colour, where it says more than "this much". */
  fill?: string;
  className?: string;
}) {
  const percent = Number.isFinite(share) ? Math.min(1, Math.max(0, share)) * 100 : 0;
  return (
    <span
      {...(label === undefined
        ? { "aria-hidden": true }
        : {
            role: "meter",
            "aria-label": label,
            "aria-valuemin": 0,
            "aria-valuemax": 100,
            "aria-valuenow": Math.round(percent),
            "aria-valuetext": label,
          })}
      className={cn("bg-foreground/8 block h-1.5 overflow-hidden rounded-full", className)}
    >
      <span
        className={cn("block h-full rounded-full motion-safe:transition-[width]", fill)}
        style={{ width: `${percent}%` }}
      />
    </span>
  );
}
