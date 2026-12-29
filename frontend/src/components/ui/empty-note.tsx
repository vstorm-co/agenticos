import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * Nothing here yet, said inside a panel, a dialog or a form section. A page's
 * own list has `ListCardEmpty`, with its drawing and its create action.
 */
export function EmptyNote({
  icon: Icon,
  title,
  children,
  action,
  as: Tag = "div",
  className,
}: {
  icon?: LucideIcon;
  title?: ReactNode;
  children: ReactNode;
  /** The one way out of it: a button or a link. */
  action?: ReactNode;
  /** `li` where it stands in for the rows of a list. */
  as?: "div" | "li";
  className?: string;
}) {
  return (
    <Tag
      className={cn(
        "bg-muted/50 text-muted-foreground flex flex-col items-center justify-center gap-2 rounded-xl px-4 py-5 text-center text-sm",
        className,
      )}
    >
      {Icon && <Icon className="size-5 shrink-0" aria-hidden />}
      {title && <p className="text-foreground font-medium">{title}</p>}
      <div className="max-w-prose text-pretty">{children}</div>
      {action}
    </Tag>
  );
}
