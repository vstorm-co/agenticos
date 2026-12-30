import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * A card's title and the sentence under it - the one header settings cards and
 * list cards share, so a settings page reads as one product rather than as the
 * four header styles it once had (a 14px title over 12px grey, a help button,
 * an icon tile, a bare bold line).
 *
 * The description stays on the page, never behind a help button: on a settings
 * card it is what says what the switch beside it does.
 */
export function CardHeading({
  title,
  description,
  status,
  titleId,
  descriptionId,
  tone = "default",
  className,
}: {
  /** Text, or the disclosure button a collapsible card wraps its title in. */
  title: ReactNode;
  description?: ReactNode;
  /** Beside the title: a badge, a setup dot. */
  status?: ReactNode;
  titleId?: string;
  descriptionId?: string;
  tone?: "default" | "danger";
  className?: string;
}) {
  return (
    <div className={cn("min-w-0 flex-1", className)}>
      {/* A badge may take the next line; a setup dot stays beside the title. */}
      <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 has-[[data-setup-dot]]:flex-nowrap">
        <h2
          id={titleId}
          className={cn(
            "min-w-0 text-base leading-6 font-semibold",
            tone === "danger" ? "text-destructive-ink" : "text-foreground",
          )}
        >
          {title}
        </h2>
        {status}
      </div>
      {description && (
        <div
          id={descriptionId}
          className="text-muted-foreground mt-0.5 max-w-2xl text-sm leading-5"
        >
          {description}
        </div>
      )}
    </div>
  );
}
