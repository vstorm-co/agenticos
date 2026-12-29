"use client";

/** Shared desktop and phone navigation chrome. Organization selection and search
 * stay above the scrollable destinations; notifications and account stay below. */

import Link from "next/link";
import { Settings, SquarePen } from "lucide-react";
import { useTranslations } from "next-intl";
import { useRef, type ReactNode } from "react";

import { ConsoleVersion } from "@/components/layout/console-version";

import { NotificationBell } from "@/components/layout/notification-bell";
import { SidebarUser } from "@/components/layout/sidebar-user";
import { OrganizationSwitcher } from "@/components/layout/organization-switcher";
import { buttonVariants } from "@/components/ui/button";
import { SCROLL_FADE_Y, useScrollFade } from "@/components/ui/scroll-fade";
import { cn } from "@/lib/utils";
import { IconTooltip } from "@/components/ui/tooltip";
import { ROUTES } from "@/lib/constants";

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
  /** Phone navigation has its own heading. */
  drawer?: boolean;
  chatOnly?: boolean;
  modeSwitch?: ReactNode;
}) {
  const t = useTranslations("workspaceHome");
  // Groups opened past the column's height scroll under the footer; the fade
  // says so instead of half an icon peeking out above it.
  const destinations = useRef<HTMLDivElement>(null);
  useScrollFade(destinations, "y");
  const nav = useTranslations("nav");
  return (
    <>
      <div className={cn("shrink-0 pt-1", collapsed ? "flex justify-center px-1 pb-2" : "px-3")}>
        <OrganizationSwitcher collapsed={collapsed} onNavigate={onNavigate} />
      </div>
      <div
        className={cn(
          "flex shrink-0",
          chatOnly ? "pt-2 pb-1" : "py-2",
          collapsed ? "justify-center px-1" : "px-3",
        )}
      >
        <Link
          href="/chat?new=workspace"
          onClick={onNavigate}
          aria-label={collapsed ? t("newChat") : undefined}
          title={collapsed ? t("newChat") : undefined}
          className={cn(
            buttonVariants({ variant: drawer ? "ghost" : "outline" }),
            // A page's own action is the one dark button on it.
            !drawer && "border-border bg-background hover:bg-background hover:border-foreground/25",
            collapsed ? "size-9 p-0" : "w-full justify-start gap-2 px-3",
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

      <div
        className={cn(
          "flex shrink-0 flex-col gap-1 py-2",
          drawer && "pt-1",
          collapsed ? "items-center px-1" : "px-3",
        )}
      >
        {!chatOnly && <ConsoleVersion collapsed={collapsed} />}
        {drawer && modeSwitch}
        {/* The person and the two things they reach for from anywhere, on one
            row: what happened while they were away, and their settings. */}
        <div className={cn("flex min-w-0 items-center gap-0.5", collapsed && "flex-col-reverse")}>
          <div className={cn(!collapsed && "min-w-0 flex-1")}>
            <SidebarUser compact={collapsed} onNavigate={onNavigate} />
          </div>
          {!chatOnly && (
            <>
              {!drawer && <NotificationBell variant="icon" />}
              {!collapsed && (
                <IconTooltip label={nav("settings")}>
                  <Link
                    href={drawer ? ROUTES.SETTINGS : ROUTES.SETTINGS_PROFILE}
                    onClick={onNavigate}
                    aria-label={nav("settings")}
                    className="text-muted-foreground hover:text-foreground hover:bg-control-hover focus-visible:ring-ring touch-hit inline-flex size-9 shrink-0 items-center justify-center rounded-lg transition-colors outline-none focus-visible:ring-2"
                  >
                    <Settings className="size-[18px]" strokeWidth={1.75} aria-hidden />
                  </Link>
                </IconTooltip>
              )}
            </>
          )}
        </div>
      </div>
    </>
  );
}
