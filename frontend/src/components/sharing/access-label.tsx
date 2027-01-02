import type { LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";

/** Who can reach something, said the same way on a card and in a table: an icon and a word. */
export function AccessLabel({
  icon: Icon,
  label,
  className,
}: {
  icon: LucideIcon;
  label: string;
  className?: string;
}) {
  return (
    <span
      className={cn("text-muted-foreground flex min-w-0 items-center gap-1.5 text-xs", className)}
    >
      <Icon className="size-3.5 shrink-0" aria-hidden />
      <span className="truncate" title={label}>
        {label}
      </span>
    </span>
  );
}
