import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

/**
 * One choice of a few, pressed or not: a sort, a folder, a version, a layer.
 *
 * Ink for the chosen one, the same register as the primary button, so the accent
 * stays out of filter chrome. As a tab it answers with `aria-selected` instead.
 */
export function FilterChip({
  active,
  className,
  role,
  ...props
}: ComponentProps<"button"> & { active: boolean }) {
  return (
    <button
      type="button"
      role={role}
      {...(role === "tab" ? { "aria-selected": active } : { "aria-pressed": active })}
      className={cn(
        "focus-visible:ring-ring touch:min-h-10 inline-flex shrink-0 touch-manipulation items-center gap-1 rounded-full border px-3 py-1 text-xs font-medium transition-colors focus-visible:ring-2 focus-visible:outline-none disabled:cursor-not-allowed disabled:border-dashed",
        active
          ? "bg-primary text-primary-foreground border-transparent"
          : "text-muted-foreground hover:bg-accent hover:text-foreground border-border",
        className,
      )}
      {...props}
    />
  );
}
