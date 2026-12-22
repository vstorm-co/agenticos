import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";

/** What the room did together, under the message it began with: a call, a poll. */
export function RoomCard({
  icon: Icon,
  title,
  detail,
  aside,
  live = false,
  label,
  children,
  ...data
}: {
  icon: LucideIcon;
  title: string;
  detail: ReactNode;
  aside?: ReactNode;
  /** It goes on right now. */
  live?: boolean;
  label: string;
  children?: ReactNode;
  "data-room-call"?: string;
}) {
  return (
    <section
      {...data}
      aria-label={label}
      className="bg-card border-border mt-1 mb-2 w-full max-w-lg overflow-hidden rounded-[1.25rem] border"
    >
      <div className="flex items-center gap-3 px-4 py-3">
        <span
          className={cn(
            "grid size-9 shrink-0 place-items-center rounded-full",
            live ? "bg-success text-background" : "bg-control text-muted-foreground",
          )}
        >
          <Icon className="size-4" aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <h4 className="text-sm font-medium wrap-anywhere">{title}</h4>
          <p className="text-muted-foreground text-xs wrap-anywhere">{detail}</p>
        </div>
        {aside}
      </div>
      {children}
    </section>
  );
}
