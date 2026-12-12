"use client";

import { IconTooltip } from "@/components/ui/tooltip";
import { useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { notificationSummary } from "@/lib/notification-summary";

import {
  Badge,
  BellGlyph,
  Popover,
  PopoverContent,
  PopoverTrigger,
  RingingBell,
  Sheet,
  SheetClose,
  SheetContent,
  SheetTitle,
} from "@/components/ui";
import { OutcomeActions } from "@/components/chat/outcome-cards";
import { NotificationGlyph, NotificationMeta } from "@/components/layout/notification-glyph";
import { useNotificationInbox, useUnreadNotificationCount } from "@/hooks";
import { isInAppPath } from "@/lib/notification-link";
import { groupRepeats, type NotificationGroup } from "@/lib/notification-repeats";
import { useSidebarStore } from "@/stores";
import { cn, timeAgo } from "@/lib/utils";

const phoneQuery = "(max-width: 767px)";
function subscribeToViewport(onChange: () => void) {
  const query = window.matchMedia(phoneQuery);
  query.addEventListener("change", onChange);
  return () => query.removeEventListener("change", onChange);
}
function isPhoneViewport() {
  return window.matchMedia(phoneQuery).matches;
}

interface NotificationBellProps {
  /** The sidebar row (icon, label, badge) above `md`; a bare icon below it,
   * where `MobileHeader` has no room for a labelled row. */
  variant?: "row" | "icon";
  /** Restyles the icon variant's button, such as the phone bar's round one. */
  className?: string;
  /**
   * The ring around the icon variant's count, in the colour of the surface the
   * bell sits on: the sidebar's own by default, the page's in the phone bar.
   */
  badgeRing?: string;
}

/**
 * The bell (#1598): a polled unread badge that stays live while the popover
 * is closed, and a paginated list that only has to be current once it is
 * open - `useNotificationInbox(open)` is what draws that line.
 *
 * The glyph swings when the count goes up, which is the whole reason it is a
 * drawn bell rather than a lucide icon: a badge changing from 2 to 3 in the
 * corner of a sidebar is a thing nobody sees, and this is the one control in
 * the console whose job is to be noticed without being looked at.
 */
export function NotificationBell({
  variant = "row",
  className,
  badgeRing = "ring-sidebar",
}: NotificationBellProps) {
  const [open, setOpen] = useState(false);
  const phone = useSyncExternalStore(subscribeToViewport, isPhoneViewport, () => false);
  const t = useTranslations("nav");
  const tNotifications = useTranslations("notifications");
  const { count: unread, approximate } = useUnreadNotificationCount();
  const label = tNotifications("triggerLabel", { count: unread });

  const trigger =
    variant === "row" ? (
      <button
        type="button"
        data-tour="notification-bell"
        onClick={phone ? () => setOpen(true) : undefined}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={label}
        className="text-muted-foreground hover:bg-accent/60 hover:text-foreground focus-visible:ring-ring flex w-full items-center gap-2.5 rounded-md px-2.5 py-1.5 text-sm transition-colors outline-none focus-visible:ring-1"
      >
        {/* The bare bell here, not `BellGlyph`: this row already ends in a
                count, and a badge orbiting the icon would sit on top of the
                label between them. */}
        <RingingBell count={unread} className="h-4 w-4 shrink-0" />
        <span className="flex-1 text-left">{t("notifications")}</span>
        <UnreadBadge count={unread} />
      </button>
    ) : (
      <BellGlyph
        data-tour="notification-bell"
        onClick={phone ? () => setOpen(true) : undefined}
        aria-haspopup="dialog"
        aria-expanded={open}
        count={unread}
        label={label}
        size={36}
        // The number, not a dot: "something is waiting" is not enough to
        // decide whether to look now. In ink like the rest of the chrome, not
        // the accent: a count is information, not a call to action.
        variant="count"
        color="primary"
        badgeClassName={cn("ring-2", badgeRing)}
        className={cn(
          "text-muted-foreground hover:text-foreground touch-hit shrink-0 rounded-lg",
          className,
        )}
      />
    );
  const panel = (
    <NotificationPanel
      open={open}
      unread={unread}
      approximate={approximate}
      onNavigate={() => {
        setOpen(false);
        if (phone) useSidebarStore.getState().close();
      }}
      phone={phone}
      onClose={() => setOpen(false)}
    />
  );
  if (phone) {
    return (
      <>
        {trigger}
        <Sheet open={open} onOpenChange={setOpen}>
          <SheetContent side="bottom" className="overflow-hidden p-0 pb-[var(--safe-bottom)]">
            {panel}
          </SheetContent>
        </Sheet>
      </>
    );
  }
  return (
    <Popover open={open} onOpenChange={setOpen}>
      {variant === "icon" ? (
        <IconTooltip label={label}>
          <PopoverTrigger asChild>{trigger}</PopoverTrigger>
        </IconTooltip>
      ) : (
        <PopoverTrigger asChild>{trigger}</PopoverTrigger>
      )}
      <PopoverContent
        side={variant === "row" ? "right" : "bottom"}
        align="start"
        // Keep desktop panels clear of the window edge.
        collisionPadding={12}
        aria-label={t("notifications")}
        className="bg-popover w-[min(26rem,calc(100vw-1.5rem))] p-0"
      >
        {panel}
      </PopoverContent>
    </Popover>
  );
}

function UnreadBadge({ count }: { count: number }) {
  const t = useTranslations("notifications");
  if (count === 0) return null;
  return (
    <Badge
      variant="default"
      aria-label={t("unreadCount", { count })}
      className="h-5 min-w-5 shrink-0 justify-center rounded-full px-1 text-xs leading-none"
    >
      {count > 99 ? "99+" : count}
    </Badge>
  );
}

function NotificationPanel({
  open,
  unread,
  approximate,
  onNavigate,
  phone,
  onClose,
}: {
  open: boolean;
  unread: number;
  approximate: boolean;
  onNavigate: () => void;
  phone: boolean;
  onClose: () => void;
}) {
  const tNav = useTranslations("nav");
  const t = useTranslations("notifications");
  const {
    notifications,
    isLoading,
    error,
    hasMore,
    isLoadingMore,
    loadMore,
    markRead,
    markAllRead,
    dismiss,
    clearAll,
  } = useNotificationInbox(open);

  // Not `notifications.some(...)`: the loaded page can be all-read while an
  // unpaged older page still holds an unread row, and "mark all read" must
  // stay offered until the same unread-count query the badge itself reads
  // says there is nothing left.
  // `approximate` counts too: a bounded scan whose whole window was rows the
  // read-time gate hides reports zero with rows still behind it, and hiding the
  // sweep on that number is hiding the only control that reaches them (#1761).
  const hasUnread = unread > 0 || approximate;
  // Clearing, unlike marking read, is about what is *listed* - so this one is
  // answered by the page on screen, which is the thing the button empties.
  const hasAny = notifications.length > 0;

  return (
    <div
      className={cn(
        "flex min-h-0 flex-col",
        phone
          ? "max-h-[calc(var(--app-height,100dvh)-var(--shell-inset-top,0px)-var(--safe-bottom)-1rem)]"
          : "max-h-[min(32rem,var(--radix-popover-content-available-height))]",
      )}
    >
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b px-4 py-3">
        {phone ? (
          <SheetTitle className="text-base">{tNav("notifications")}</SheetTitle>
        ) : (
          <div className="flex items-center gap-2">
            <h3 className="text-foreground text-sm font-semibold">{tNav("notifications")}</h3>
            <UnreadBadge count={unread} />
          </div>
        )}
        <div className="flex shrink-0 items-center gap-0.5">
          {hasUnread ? (
            <button
              type="button"
              onClick={() => void markAllRead().catch(() => {})}
              className="text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-ring touch:min-h-10 min-h-8 rounded-md px-2 text-[13px] transition-colors outline-none focus-visible:ring-2"
            >
              {t("markAllRead")}
            </button>
          ) : null}
          {hasAny ? (
            <button
              type="button"
              onClick={() => void clearAll().catch(() => {})}
              className="text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-ring touch:min-h-10 min-h-8 rounded-md px-2 text-[13px] transition-colors outline-none focus-visible:ring-2"
            >
              {t("clearAll")}
            </button>
          ) : null}
          {phone ? <SheetClose onClick={onClose} /> : null}
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-2">
        {isLoading ? (
          <PanelSkeleton />
        ) : error ? (
          <p className="text-muted-foreground p-4 text-center text-sm">{error}</p>
        ) : notifications.length === 0 ? (
          <div className="flex flex-col items-center gap-1 py-8 text-center">
            <p className="text-foreground text-sm font-medium">{t("empty.title")}</p>
            <p className="text-muted-foreground max-w-60 text-xs">{t("empty.description")}</p>
          </div>
        ) : (
          <>
            <ul className="space-y-0.5">
              {groupRepeats(notifications).map((group) => (
                <NotificationRow
                  key={group.item.id}
                  group={group}
                  onRead={markRead}
                  onDismiss={dismiss}
                  onNavigate={onNavigate}
                />
              ))}
            </ul>
            {hasMore ? (
              <button
                type="button"
                onClick={loadMore}
                disabled={isLoadingMore}
                className="text-muted-foreground hover:text-foreground touch:min-h-10 min-h-9 w-full py-2 text-center text-xs disabled:opacity-50"
              >
                {t("loadMore")}
              </button>
            ) : null}
          </>
        )}
      </div>
    </div>
  );
}

function PanelSkeleton() {
  const t = useTranslations("dashboard.states");
  return (
    <div role="status" aria-label={t("loading")} className="animate-pulse space-y-3 p-2">
      {Array.from({ length: 3 }, (_, index) => (
        <div
          key={index}
          className="bg-muted h-8 rounded"
          style={{ width: `${100 - index * 12}%` }}
        />
      ))}
    </div>
  );
}

function NotificationRow({
  group,
  onRead,
  onDismiss,
  onNavigate,
}: {
  group: NotificationGroup;
  onRead: (id: string) => Promise<void>;
  onDismiss: (id: string) => Promise<void>;
  onNavigate: () => void;
}) {
  const tTime = useTranslations("time");
  const tNotifications = useTranslations("notifications");
  const tStop = useTranslations("improvement.stop");
  const locale = useLocale();
  const { item, repeats } = group;
  const unreadIds = repeats.filter((entry) => entry.read_at === null).map((entry) => entry.id);
  const unread = unreadIds.length > 0;
  const rowClassName =
    "focus-visible:ring-ring flex w-full items-start gap-2.5 rounded-lg px-3 py-2.5 pr-9 text-left outline-none focus-visible:ring-2";

  // A row's own click is fire-and-forget: nothing here needs to know its
  // outcome, but an unhandled rejection (a row the read-time gate has since
  // hidden, a dropped connection) must not reach the console as one.
  const handleRead = () => {
    for (const id of unreadIds) {
      onRead(id).catch(() => {});
    }
  };

  // The bell lives in the persistent dashboard layout, so a sub-route
  // navigation no longer unmounts it: without this the popover would sit open
  // over the page it just opened, and a row pointing at the page the reader is
  // already on would look like a click that did nothing at all.
  const handleClick = () => {
    handleRead();
    onNavigate();
  };

  const content = (
    <>
      <NotificationGlyph item={item} />
      <span className="min-w-0 flex-1">
        <span className="sr-only">
          {unread ? tNotifications("rowUnread") : tNotifications("rowRead")}
        </span>
        <span
          className={cn(
            "block text-sm leading-5 break-words",
            unread ? "text-foreground font-medium" : "text-muted-foreground",
          )}
        >
          {notificationSummary(item, tNotifications, tStop, locale)}
        </span>
        <NotificationMeta item={item}>
          {timeAgo(item.created_at, tTime, locale)}
          {repeats.length > 1 ? (
            <span
              aria-label={tNotifications("repeated", { count: repeats.length })}
              className="bg-muted text-foreground/80 rounded px-1.5 font-medium tabular-nums"
            >
              ×{repeats.length}
            </span>
          ) : null}
        </NotificationMeta>
      </span>
      <span
        aria-hidden
        className={cn(
          "mt-1.5 size-1.5 shrink-0 rounded-full",
          unread ? "bg-primary" : "bg-transparent",
        )}
      />
    </>
  );

  // `context_url` is a console path (`notifications.py`'s own `_link`), which
  // the router swaps under the layout already mounted rather than reloading the
  // document to reach. A row written before the column changed meaning still
  // carries an origin, and nothing migrates those - it keeps the plain anchor
  // every row used to have, and `prefetch={false}` keeps a page of rows from
  // fetching a page of dynamic routes nobody asked for.
  const body = !item.context_url ? (
    <button
      type="button"
      onClick={handleRead}
      disabled={!unread}
      className={cn(rowClassName, !unread && "cursor-default")}
    >
      {content}
    </button>
  ) : isInAppPath(item.context_url) ? (
    <Link href={item.context_url} prefetch={false} onClick={handleClick} className={rowClassName}>
      {content}
    </Link>
  ) : (
    <a href={item.context_url} onClick={handleClick} className={rowClassName}>
      {content}
    </a>
  );

  return (
    // `group` and a sibling, not a button inside the row: the row is itself an
    // anchor or a button, and a nested one is invalid markup that swallows the
    // outer click in whichever direction the browser resolves it.
    // The whole card lights up under the pointer, its Seen / Done row included:
    // they are one notification, and a highlight that stops above the buttons
    // reads as two.
    <li className="group hover:bg-foreground/[0.04] relative rounded-lg transition-colors">
      {body}
      {item.outcome_id && item.event_type !== "approval_requested" && (
        <OutcomeActions id={item.outcome_id} via="inbox" className="px-3 pb-3 pl-14" />
      )}
      <button
        type="button"
        onClick={() =>
          void Promise.all(repeats.map((entry) => onDismiss(entry.id))).catch(() => {})
        }
        aria-label={tNotifications("dismissRow")}
        // Revealed on hover, and on focus for anyone tabbing - kept mounted
        // either way, because a control that only exists on hover is one a
        // keyboard never reaches. `touch:` keeps it out permanently on a device
        // that cannot hover at all, where a tap produces no `focus-visible`
        // either and there would otherwise be no way to find it.
        className="text-muted-foreground hover:text-foreground focus-visible:ring-ring touch:opacity-100 touch-hit absolute top-1.5 right-1 flex size-11 items-center justify-center rounded-lg opacity-0 transition-opacity outline-none group-focus-within:opacity-100 group-hover:opacity-100 focus-visible:opacity-100 focus-visible:ring-2 sm:size-7"
      >
        <X className="h-3 w-3" aria-hidden />
      </button>
    </li>
  );
}
