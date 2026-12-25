import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";

/**
 * One thing a turn made or changed, drawn as the thing itself.
 *
 * Every result card is this frame, so a table, an agent and a routine under one
 * answer read as one list: what it is on the first line, what matters about it in
 * the middle, and what to do next at the foot.
 */
export function ResultCard({
  label,
  children,
  className,
}: {
  /** The accessible name: the object's own name. */
  label: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section
      aria-label={label}
      className={cn(
        "bg-card step-in w-full max-w-xl min-w-0 overflow-hidden rounded-2xl border motion-reduce:animate-none",
        className,
      )}
    >
      {children}
    </section>
  );
}

/** The muted tile an object without a face of its own leads with. */
export function ResultMark({ icon: Icon }: { icon: LucideIcon }) {
  return (
    <span className="bg-muted text-foreground/70 grid size-9 shrink-0 place-items-center rounded-lg">
      <Icon className="size-4.5" aria-hidden />
    </span>
  );
}

export function ResultHeader({
  mark,
  title,
  subtitle,
  action,
}: {
  mark: ReactNode;
  title: string;
  subtitle?: ReactNode;
  /** One state or one way in, on the right. */
  action?: ReactNode;
}) {
  return (
    <header className="flex min-w-0 items-center gap-3 px-4 py-3.5">
      {mark}
      <div className="min-w-0 flex-1">
        <h3 className="truncate text-[15px] leading-5 font-semibold">{title}</h3>
        {subtitle && (
          <p className="text-muted-foreground mt-0.5 line-clamp-2 text-[13px] leading-[1.125rem]">
            {subtitle}
          </p>
        )}
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </header>
  );
}

/** Two or three facts side by side; on a phone one box of rows, each value beside its label. */
export function ResultFacts({ facts }: { facts: { label: string; value: ReactNode }[] }) {
  return (
    <dl
      className={cn(
        "max-sm:bg-muted/50 grid gap-2 px-4 pb-4 max-sm:mx-4 max-sm:mb-4 max-sm:gap-0 max-sm:rounded-xl max-sm:px-3 max-sm:py-1",
        facts.length === 2 ? "sm:grid-cols-2" : "sm:grid-cols-3",
      )}
    >
      {facts.map((fact) => (
        <div
          key={fact.label}
          className="sm:bg-muted/50 min-w-0 max-sm:flex max-sm:items-center max-sm:justify-between max-sm:gap-4 max-sm:py-2 sm:rounded-xl sm:px-3 sm:py-2.5"
        >
          <dt className="text-muted-foreground shrink-0 text-xs">{fact.label}</dt>
          <dd className="min-w-0 truncate text-sm font-medium sm:mt-1">{fact.value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function ResultRows({
  children,
  flush = false,
}: {
  children: ReactNode;
  /** The card has no header, so the first row is its top. */
  flush?: boolean;
}) {
  return <ul className={cn("divide-border/70 divide-y", !flush && "border-t")}>{children}</ul>;
}

export function ResultRow({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <li className={cn("flex min-h-11 min-w-0 items-center gap-3 px-4 py-2.5 text-sm", className)}>
      {children}
    </li>
  );
}

export function ResultFooter({ children }: { children: ReactNode }) {
  return (
    <footer className="flex min-w-0 flex-wrap items-center gap-2 border-t px-4 py-3">
      {children}
    </footer>
  );
}

/** The card's own outline while its object is read, so the answer does not jump. */
export function ResultCardLoading({ label }: { label: string }) {
  return (
    <div
      role="status"
      aria-label={label}
      className="bg-card flex w-full max-w-xl items-center gap-3 rounded-2xl border px-4 py-3.5"
    >
      <span className="bg-muted size-9 shrink-0 animate-pulse rounded-lg motion-reduce:animate-none" />
      <span className="flex-1 space-y-1.5">
        <span className="bg-muted block h-3.5 w-2/5 animate-pulse rounded motion-reduce:animate-none" />
        <span className="bg-muted block h-3 w-3/5 animate-pulse rounded motion-reduce:animate-none" />
      </span>
    </div>
  );
}
