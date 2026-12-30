"use client";

import { useLocale } from "next-intl";

import { percent } from "./format";
import { cn } from "@/lib/utils";

const RADIUS = 20;
const LENGTH = 2 * Math.PI * RADIUS;

/** A share as a ring filled that far, with the number in its middle: the share unless `label` says it. */
export function ScoreRing({
  share,
  label,
  className,
}: {
  share: number;
  label?: string;
  className?: string;
}) {
  const locale = useLocale();
  return (
    <span className={cn("relative grid size-12 shrink-0 place-items-center", className)}>
      <svg viewBox="0 0 48 48" className="absolute inset-0 -rotate-90" aria-hidden>
        <circle
          cx="24"
          cy="24"
          r={RADIUS}
          fill="none"
          strokeWidth="4"
          className="stroke-foreground/10"
        />
        <circle
          cx="24"
          cy="24"
          r={RADIUS}
          fill="none"
          strokeWidth="4"
          strokeLinecap="round"
          strokeDasharray={`${share * LENGTH} ${LENGTH}`}
          className="stroke-foreground transition-[stroke-dasharray] duration-700"
        />
      </svg>
      <span className="text-[11px] font-semibold tabular-nums">
        {label ?? percent(share, locale)}
      </span>
    </span>
  );
}
