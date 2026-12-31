"use client";

import { useTranslations } from "next-intl";

import { cn } from "@/lib/utils";
import type { ActivationOutcome } from "@/types/triggers";

const TONES: Record<ActivationOutcome, string> = {
  ok: "bg-foreground/30",
  failed: "bg-foreground",
  skipped: "ring-foreground/25 ring-1 ring-inset",
  open: "bg-muted-foreground/60 motion-safe:animate-pulse",
};

/** How a routine's latest activations ended, one dot each, the newest on the right. */
export function RecentDots({ outcomes }: { outcomes: readonly ActivationOutcome[] }) {
  const t = useTranslations("triggers");
  if (outcomes.length === 0) return null;
  const label = t("recentRuns", {
    count: outcomes.length,
    failed: outcomes.filter((outcome) => outcome === "failed").length,
  });
  return (
    <span role="img" aria-label={label} title={label} className="flex shrink-0 gap-1">
      {outcomes.map((outcome, index) => (
        <span
          key={index}
          data-outcome={outcome}
          className={cn("size-1.5 rounded-full", TONES[outcome])}
        />
      ))}
    </span>
  );
}
