import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * The pieces every person sheet is built from - the deployment admin's user
 * drawer and an organization's member sheet - so the two read as one dialect:
 * facts as rows in one card, sections under an icon heading, and each account
 * action as a sentence saying what it does beside its button.
 */

/** The facts about someone, one row each, in one card. */
export function DetailList({
  label,
  className,
  children,
}: {
  label?: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <dl
      aria-label={label}
      className={cn(
        "border-border divide-border bg-card max-md:divide-border/60 max-md:bg-muted/50 divide-y rounded-xl border max-md:rounded-[1.25rem] max-md:border-0",
        className,
      )}
    >
      {children}
    </dl>
  );
}

/** One fact: the label on the left, the value (or the control) on the right. */
export function DetailRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-h-11 items-center justify-between gap-3 px-4 py-2 max-md:min-h-12 max-md:flex-wrap max-md:gap-x-2 max-md:gap-y-1 max-md:px-3">
      <dt className="text-muted-foreground min-w-0 text-xs wrap-anywhere md:shrink-0">{label}</dt>
      <dd className="text-foreground flex min-w-0 items-center justify-end gap-2 text-right text-xs wrap-anywhere max-md:ms-auto max-md:max-w-full max-md:has-[button]:flex-1 max-md:has-[button]:basis-[12rem] max-md:[&>button]:-my-1.5 max-md:[&>button]:-me-2 max-md:[&>button]:size-11">
        {children}
      </dd>
    </div>
  );
}

/** A block of the sheet under its own heading. */
export function DetailSection({
  title,
  icon: Icon,
  className,
  children,
}: {
  title: string;
  icon?: LucideIcon;
  className?: string;
  children: ReactNode;
}) {
  return (
    <section className={cn("mt-7", className)}>
      <h3 className="text-foreground mb-3 flex items-center gap-2 text-sm font-semibold">
        {Icon && <Icon className="size-4" aria-hidden />}
        {title}
      </h3>
      {children}
    </section>
  );
}

/** The account actions, one row each, in one card. */
export function DetailActions({ children }: { children: ReactNode }) {
  return (
    <div className="divide-border bg-card max-md:divide-border/60 max-md:bg-muted/50 @container/account-actions divide-y rounded-xl border max-md:rounded-[1.25rem] max-md:border-0">
      {children}
    </div>
  );
}

/** One action: what it does, then the button that does it. */
export function DetailAction({
  description,
  children,
}: {
  description: string;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-x-4 gap-y-2 px-4 py-3 @min-[26rem]/account-actions:flex-row @min-[26rem]/account-actions:items-center">
      <p className="text-muted-foreground min-w-0 text-xs leading-5 @min-[26rem]/account-actions:flex-1">
        {description}
      </p>
      <div className="ms-auto flex max-w-full max-md:w-full [&>button]:h-auto [&>button]:min-h-9 [&>button]:py-2 [&>button]:whitespace-normal max-md:[&>button]:min-h-11 max-md:[&>button]:w-full">
        {children}
      </div>
    </div>
  );
}
