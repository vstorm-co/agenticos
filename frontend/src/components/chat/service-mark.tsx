"use client";

import { useState, type ReactNode } from "react";

import { BrandIcon } from "@/components/icons/brand-icon";
import { logoDataUri } from "@/lib/mcp-catalog";
import type { ToolStep } from "@/lib/tool-steps";
import { cn } from "@/lib/utils";

/** Logos a folded run shows before it counts on the reader to open it. */
const SHOWN = 3;

/** Which service a step acted in, or null for one of our own. */
export function serviceOf(step: Pick<ToolStep, "brand" | "logoDomain">): string | null {
  return step.brand ?? step.logoDomain ?? null;
}

/**
 * The logo of the service a step acted in, and `fallback` where it has none: a tool
 * of ours, or a server whose logo nobody has.
 */
export function ServiceMark({
  step,
  className,
  fallback = null,
}: {
  step: Pick<ToolStep, "brand" | "logoDomain">;
  className?: string;
  fallback?: ReactNode;
}) {
  const [missing, setMissing] = useState(false);
  const size = cn("size-4 shrink-0", className);
  if (step.brand) return <BrandIcon name={step.brand} className={size} />;
  if (!step.logoDomain || missing) return fallback;
  return (
    // eslint-disable-next-line @next/next/no-img-element -- a bundled brand URI
    <img
      src={logoDataUri(step.logoDomain)}
      alt=""
      aria-hidden
      onError={() => setMissing(true)}
      className={cn(size, "rounded-[22%] object-contain")}
    />
  );
}

/** Every service a run of steps acted in, once each, in the order it got to them. */
export function ServiceMarks({ steps }: { steps: readonly ToolStep[] }) {
  const services = new Map(steps.map((step) => [serviceOf(step), step]));
  services.delete(null);
  if (services.size === 0) return null;
  return (
    <span className="flex shrink-0 items-center gap-1" aria-hidden data-service-marks>
      {[...services].slice(0, SHOWN).map(([service, step]) => (
        <ServiceMark key={service} step={step} />
      ))}
    </span>
  );
}
