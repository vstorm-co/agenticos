import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export type StatusTone = "neutral" | "success" | "running" | "warning" | "destructive";

const DOT: Record<StatusTone, string> = {
  neutral: "bg-muted-foreground/50",
  success: "bg-success",
  running: "bg-brand animate-pulse motion-reduce:animate-none",
  warning: "bg-warning",
  destructive: "bg-destructive",
};

/** The states that ask for something keep their ink; the rest stay as quiet as the row. */
const INK: Record<StatusTone, string> = {
  neutral: "text-muted-foreground",
  success: "text-muted-foreground",
  running: "text-muted-foreground",
  warning: "text-warning-ink",
  destructive: "text-destructive-ink",
};

/** A status in a table: a dot beside small text, never a filled pill. */
export function StatusText({
  tone = "neutral",
  title,
  className,
  children,
}: {
  tone?: StatusTone;
  title?: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <span
      title={title}
      className={cn(
        "inline-flex items-center gap-2 text-xs whitespace-nowrap",
        INK[tone],
        className,
      )}
    >
      <StatusToneDot tone={tone} />
      {children}
    </span>
  );
}

/** The dot alone, before the same status in a menu. */
export function StatusToneDot({ tone }: { tone: StatusTone }) {
  return <span aria-hidden className={cn("size-1.5 shrink-0 rounded-full", DOT[tone])} />;
}
