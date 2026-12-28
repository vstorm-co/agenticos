"use client";

import { forwardRef, type HTMLAttributes } from "react";

import { Card } from "./card";
import type { RingTone } from "./status-ring";
import { cn } from "@/lib/utils";

/**
 * Resource galleries share one frame; their domain owns links, state and actions.
 *
 * The whole card answers the pointer, since the whole card is the link: a
 * firmer edge, and a slight give while the card's
 * own link or trigger is pressed - not while a button on it is.
 */
export const ResourceCard = forwardRef<HTMLDivElement, HTMLAttributes<HTMLDivElement>>(
  ({ className, ...props }, ref) => (
    <Card
      ref={ref}
      data-slot="resource-card"
      className={cn(
        "hover:border-foreground/25 relative flex h-full min-h-36 flex-col rounded-2xl p-4 transition-[border-color,scale] duration-150 ease-out motion-safe:has-[.resource-card-trigger:active]:scale-[0.99] motion-safe:has-[>a.absolute:active]:scale-[0.99]",
        className,
      )}
      {...props}
    />
  ),
);
ResourceCard.displayName = "ResourceCard";

/** Its visual focus and hit target extend to the card frame, below secondary actions. */
export const RESOURCE_CARD_TRIGGER =
  "resource-card-trigger flex w-full flex-1 flex-col rounded-[inherit] text-left outline-none after:absolute after:inset-0 after:rounded-[inherit] focus-visible:after:outline-2 focus-visible:after:outline-offset-[-2px] focus-visible:after:outline-ring";

export function ResourceCardHeader({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      data-slot="resource-header"
      className={cn("relative flex items-start gap-3", className)}
      {...props}
    />
  );
}

export function ResourceCardDescription({
  className,
  ...props
}: HTMLAttributes<HTMLParagraphElement>) {
  return (
    <p
      data-slot="resource-description"
      className={cn(
        "text-muted-foreground relative my-3 line-clamp-2 flex-1 text-sm break-words",
        className,
      )}
      {...props}
    />
  );
}

export function ResourceCardFooter({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      data-slot="resource-footer"
      className={cn("relative mt-auto flex flex-wrap items-center gap-2 pt-2", className)}
      {...props}
    />
  );
}

/**
 * What state a resource is in, beside who may use it.
 *
 * In use is the usual state and the one nobody looks for, so it is only read
 * out; a draft or something put away says so in a word and a dot.
 */
export function ResourceState({ tone, children }: { tone: RingTone; children: string }) {
  if (tone === "live") {
    return (
      <span data-resource-state={tone} className="sr-only">
        {children}
      </span>
    );
  }
  return (
    <span
      data-resource-state={tone}
      className="text-muted-foreground inline-flex shrink-0 items-center gap-1.5 text-xs"
    >
      <span
        aria-hidden
        className={cn(
          "size-1.5 rounded-full",
          tone === "draft" ? "bg-warning" : "bg-muted-foreground/50",
        )}
      />
      {children}
    </span>
  );
}
