import { CircleAlert } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

interface ErrorNoticeProps {
  /** What went wrong, in a few words. Without it the children are the whole message. */
  title?: ReactNode;
  children?: ReactNode;
  /** What the reader can do about it. */
  action?: ReactNode;
  /** No surface of its own, for a place that is already a message: an answer, a card. */
  frameless?: boolean;
  id?: string;
  className?: string;
}

/**
 * Something failed, said where it happened.
 *
 * The icon carries the colour and the rest reads like the page around it. The
 * action sits at the end of the row; a frameless notice puts it under the text,
 * where the actions of an answer are.
 */
export function ErrorNotice({
  title,
  children,
  action,
  frameless = false,
  id,
  className,
}: ErrorNoticeProps) {
  return (
    <div
      id={id}
      role="alert"
      className={cn(
        "text-foreground flex items-start gap-2.5 text-sm",
        !frameless && "border-border bg-card rounded-xl border px-3.5 py-2.5",
        className,
      )}
    >
      {/* One line tall, so the icon is centred on the first line of any text size. */}
      <span className="flex h-[1lh] shrink-0 items-center">
        <CircleAlert aria-hidden className="text-destructive size-4" />
      </span>
      <div className="min-w-0 flex-1 space-y-0.5">
        {title && <p className="font-medium">{title}</p>}
        {children && (
          <div className={cn("wrap-anywhere", title && "text-muted-foreground")}>{children}</div>
        )}
        {frameless && action && (
          <div className="-ms-2.5 flex flex-wrap items-center gap-1 pt-1">{action}</div>
        )}
      </div>
      {!frameless && action && (
        <div className="flex shrink-0 items-center gap-2 self-center">{action}</div>
      )}
    </div>
  );
}
