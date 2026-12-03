"use client";

/**
 * The top bar, on the only viewports that still have one.
 *
 * Above `md` there is no header: the brand heads the column, and search, the
 * organization, language, theme and the account moved into it (see
 * `SidebarShell`). Below `md` the column is a slide-over, so a button has to
 * exist to open it - that button and the brand are most of this file, and
 * the reason it is named for the viewport rather than for the page.
 *
 * The bell is the one control repeated here rather than left to the drawer:
 * unread state is worth seeing without first opening the column that holds it.
 * The chat has none of it: its own buttons float over the transcript there
 * (`PhoneChatBar`).
 */

import { Menu } from "lucide-react";
import { useTranslations } from "next-intl";
import { usePathname } from "next/navigation";

import { BrandLink } from "@/components/layout/brand-link";
import { NotificationBell } from "@/components/layout/notification-bell";
import { Button } from "@/components/ui";
import { useAssistant } from "@/hooks/use-assistant";
import { useScrolledTitle } from "@/hooks/use-scrolled-title";
import { pageOf } from "@/lib/assistant-bubbles";
import { cn } from "@/lib/utils";
import { useSidebarStore } from "@/stores";

export function MobileHeader() {
  const { toggle } = useSidebarStore();
  const pathname = usePathname();
  const onChat = pageOf(pathname).startsWith("/chat");
  const title = useScrolledTitle(pathname, !onChat);
  const t = useTranslations("nav");
  const { assistant } = useAssistant();
  const hasArchitect =
    assistant?.can_use &&
    assistant.agent_id !== null &&
    (assistant.status === "ready" || assistant.status === "needs_model");

  // The chat draws its own top on a phone: buttons floating over the
  // transcript, which gets the whole height (`PhoneChatBar`).
  if (onChat) return null;

  return (
    <header className="bg-background sticky top-0 z-40 flex h-12 w-full shrink-0 items-center gap-1 border-b px-3 md:hidden">
      <Button variant="ghost" size="sm" className="touch-hit size-9 p-0" onClick={toggle}>
        <Menu className="h-5 w-5" />
        <span className="sr-only">{t("toggleMenu")}</span>
      </Button>
      {/* The brand gives way to the page's title once that has scrolled up
          under the bar, centred as a navigation bar's title is. */}
      <div
        className={cn(
          "transition-opacity duration-[var(--duration-fast)]",
          title !== null && "pointer-events-none opacity-0",
        )}
        inert={title !== null}
      >
        <BrandLink />
      </div>
      <p
        aria-hidden
        data-scrolled-title
        className={cn(
          "pointer-events-none absolute inset-x-24 truncate text-center text-[15px] font-semibold transition-opacity duration-[var(--duration-fast)]",
          title === null && "opacity-0",
        )}
      >
        {title}
      </p>
      <div className="ml-auto flex items-center gap-1">
        {hasArchitect && <span aria-hidden data-architect-slot className="size-11 shrink-0" />}
        <NotificationBell variant="icon" />
      </div>
    </header>
  );
}
