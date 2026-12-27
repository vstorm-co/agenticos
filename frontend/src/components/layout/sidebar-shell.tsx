"use client";

/** Shared desktop and phone navigation chrome. Organization selection and search
 * stay above the scrollable destinations; notifications and account stay below. */

import Link from "next/link";
import { Compass, SquarePen } from "lucide-react";
import { useTranslations } from "next-intl";
import { useRef, type ReactNode } from "react";

import { SidebarDesktopOffer, SidebarPromotions } from "./sidebar-promotions";
import { useSidebarPromotions } from "@/hooks/use-sidebar-promotions";
import { ConsoleVersion } from "@/components/layout/console-version";

import { NotificationBell } from "@/components/layout/notification-bell";
import { useOnboardingResume } from "@/components/onboarding/onboarding-resume-link";
import { SidebarUser } from "@/components/layout/sidebar-user";
import { OrganizationSwitcher } from "@/components/layout/organization-switcher";
import { buttonVariants } from "@/components/ui/button";
import { SCROLL_FADE_Y, useScrollFade } from "@/components/ui/scroll-fade";
import { cn } from "@/lib/utils";
import { ConsoleNavigationDialog } from "@/components/settings/console-navigation-dialog";

function DrawerSetupLink({ onNavigate }: { onNavigate?: () => void }) {
  const { href } = useOnboardingResume();
  const t = useTranslations("start.sidebarReminder");
  return (
    <Link
      href={href}
      onClick={onNavigate}
      className="hover:bg-control-hover text-muted-foreground flex min-h-11 items-center gap-2.5 rounded-xl px-2 text-sm font-medium"
    >
      <Compass className="size-5" aria-hidden />
      {t("manualTitle")}
    </Link>
  );
}

export function SidebarShell({
  children,
  collapsed = false,
  onNavigate,
  drawer = false,
  chatOnly = false,
  modeSwitch,
}: {
  children: ReactNode;
  collapsed?: boolean;
  onNavigate?: () => void;
  /** Phone navigation has its own heading and a permanent setup link. */
  drawer?: boolean;
  chatOnly?: boolean;
  modeSwitch?: ReactNode;
}) {
  const t = useTranslations("workspaceHome");
  // Groups opened past the column's height scroll under the footer; the fade
  // says so instead of half an icon peeking out above it.
  const destinations = useRef<HTMLDivElement>(null);
  useScrollFade(destinations, "y");
  // Read once here for the setup card and the desktop icon: two readers would
  // be two requests for one decision.
  const promotions = useSidebarPromotions();
  return (
    <>
      <div className={cn("shrink-0 pt-1", collapsed ? "flex justify-center px-1 pb-2" : "px-3")}>
        <OrganizationSwitcher collapsed={collapsed} onNavigate={onNavigate} />
      </div>
      <div
        className={cn(
          "flex shrink-0",
          chatOnly ? "pt-2 pb-1" : "py-3",
          collapsed ? "justify-center px-1" : "px-3",
        )}
      >
        <Link
          href="/chat?new=workspace"
          onClick={onNavigate}
          aria-label={collapsed ? t("newChat") : undefined}
          title={collapsed ? t("newChat") : undefined}
          className={cn(
            buttonVariants({ variant: drawer ? "ghost" : "default" }),
            collapsed ? "size-10.5 p-0" : "w-full justify-start gap-2.5 px-3.5",
            !drawer && !collapsed && "h-10.5",
          )}
          data-tour="chat-start"
        >
          <SquarePen className="size-[18px]" strokeWidth={1.75} aria-hidden />
          {!collapsed && t("newChat")}
        </Link>
      </div>
      <div
        ref={destinations}
        className={cn(
          "flex min-h-0 flex-1 scrollbar-thin flex-col overflow-y-auto overscroll-contain",
          SCROLL_FADE_Y,
        )}
      >
        {children}
      </div>

      {/* The rail keeps what is looked at all day. Setup, customizing and the
          desktop app are one-off jobs, and the full column offers them. */}
      {!drawer && !collapsed && (
        <SidebarPromotions promotions={promotions} onNavigate={onNavigate} />
      )}
      <div
        className={cn(
          "flex shrink-0 flex-col gap-1 py-2",
          drawer && "pt-1",
          collapsed ? "items-center px-1" : "px-3",
        )}
      >
        {/* The language and the theme used to be
            here too, which filed "set this once" beside "find something" under
            four unlabelled glyphs; they are named rows in the account menu
            below now. */}
        {!chatOnly && (
          <div className={cn("flex items-center gap-0.5", collapsed && "flex-col")}>
            {!drawer && <NotificationBell variant="icon" />}
            {!collapsed && (
              <>
                <ConsoleNavigationDialog compact sidebar />
                <SidebarDesktopOffer promotions={promotions} />
              </>
            )}
            <ConsoleVersion collapsed={collapsed} />
          </div>
        )}
        {drawer && (
          <div className="flex flex-wrap items-center justify-between gap-x-1">
            <DrawerSetupLink onNavigate={onNavigate} />
            {modeSwitch}
          </div>
        )}
        <SidebarUser compact={collapsed} onNavigate={onNavigate} />
      </div>
    </>
  );
}
