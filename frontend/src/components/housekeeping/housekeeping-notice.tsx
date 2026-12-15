"use client";

import {
  forwardRef,
  type ComponentProps,
  type HTMLAttributes,
  type KeyboardEvent,
  type ReactNode,
  type SyntheticEvent,
} from "react";
import { Broom, type LucideIcon } from "lucide-react";

import { Button } from "@/components/ui";
import { cn } from "@/lib/utils";

/**
 * Keeps a click or key press on a review control to that control. A Review menu and
 * its dialogs render in portals, but React still bubbles their events through the
 * row that holds them, and a row that opens on click would open as well.
 *
 * Escape goes on: an open menu or dialog marks the one it handles as handled, and
 * stopping the rest would keep the page's own Escape - closing a panel - from it.
 */
export const stayInReview = {
  onClick: (event: SyntheticEvent) => event.stopPropagation(),
  onKeyDown: (event: KeyboardEvent) => {
    if (event.key !== "Escape") event.stopPropagation();
  },
};

/**
 * Holds a review menu with everything it opens - trigger, menu, dialog and the
 * dialog's overlay, whose click is how a dialog is dismissed - inside one boundary
 * that stops their events, so none of them reaches the row.
 */
export function ReviewScope({ children }: { children: ReactNode }) {
  return (
    <span className="contents" {...stayInReview}>
      {children}
    </span>
  );
}

/**
 * The Review button of every housekeeping surface: a banner, a panel, a card
 * footer, a notice, the dashboard card. It forwards its ref so a menu can open
 * from it.
 */
export const ReviewButton = forwardRef<
  HTMLButtonElement,
  Omit<ComponentProps<typeof Button>, "variant" | "size">
>(({ className, children, onClick, onKeyDown, ...props }, ref) => (
  <Button
    ref={ref}
    variant="outline"
    size="sm"
    className={cn("h-8 gap-1.5", className)}
    onClick={(event) => {
      stayInReview.onClick(event);
      onClick?.(event);
    }}
    onKeyDown={(event) => {
      stayInReview.onKeyDown(event);
      onKeyDown?.(event);
    }}
    {...props}
  >
    <Broom aria-hidden className="h-3.5 w-3.5" />
    {children}
  </Button>
));
ReviewButton.displayName = "ReviewButton";

const TONES = {
  warning: { frame: "border-warning/40 bg-warning/5", icon: "text-warning" },
  neutral: { frame: "border-foreground/8 bg-muted/30", icon: "text-muted-foreground" },
} as const;

interface HousekeepingNoticeProps extends Omit<HTMLAttributes<HTMLDivElement>, "title"> {
  icon?: LucideIcon;
  /** Something to review is `warning`; what is only reported, such as usage, is `neutral`. */
  tone?: keyof typeof TONES;
  title?: ReactNode;
  /** The title's element: a heading where the notice opens a section of the page. */
  titleAs?: "p" | "h2" | "h3";
  /** Kept in a column of their own on the right, which the text never runs into. */
  actions?: ReactNode;
}

/**
 * The one frame for housekeeping's banners, panels and notices: the icon and text
 * centred on the left, the actions in a fixed column on the right. In a narrow
 * container the actions drop below the text, still aligned to the right.
 */
export function HousekeepingNotice({
  icon: Icon = Broom,
  tone = "warning",
  title,
  titleAs: Title = "p",
  actions,
  className,
  children,
  ...props
}: HousekeepingNoticeProps) {
  return (
    <div
      className={cn("@container/notice rounded-xl border text-sm", TONES[tone].frame, className)}
      data-tone={tone}
      {...props}
    >
      <div className="flex flex-col gap-3 p-3 @md/notice:flex-row @md/notice:items-center">
        <div className="flex min-w-0 flex-1 items-center gap-3">
          <Icon aria-hidden className={cn("h-4 w-4 shrink-0", TONES[tone].icon)} />
          <div className="min-w-0 flex-1 space-y-1">
            {title !== undefined && <Title className="font-medium">{title}</Title>}
            {children}
          </div>
        </div>
        {actions !== undefined && (
          <div className="flex shrink-0 items-center justify-end gap-2">{actions}</div>
        )}
      </div>
    </div>
  );
}

/**
 * One item of a notice that lists several, each with its own actions in the same
 * right-hand column.
 */
export function HousekeepingNoticeRow({
  actions,
  className,
  children,
}: {
  actions?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div
      className={cn(
        "flex flex-col gap-2 @md/notice:flex-row @md/notice:items-center @md/notice:gap-3",
        className,
      )}
    >
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">{children}</div>
      {actions !== undefined && (
        <div className="flex shrink-0 items-center justify-end gap-2">{actions}</div>
      )}
    </div>
  );
}
