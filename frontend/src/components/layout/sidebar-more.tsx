"use client";

import Link from "next/link";
import { LayoutGrid } from "lucide-react";
import { useTranslations } from "next-intl";

import { useConsolePresentation } from "@/components/settings/console-experience-provider";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { SIDEBAR_NAV_LINK } from "@/components/ui/control-styles";
import { usePermissions } from "@/hooks/use-permissions";
import { NAV_GROUPS, type NavItem } from "@/lib/nav-sections";
import { cn } from "@/lib/utils";
import type { Permission } from "@/types/permissions";

/**
 * The hidden destinations a person may open, in the sidebar's own order.
 *
 * The same two filters the sidebar applies - the groups it draws and the
 * permission each entry needs - so More never offers a page the full sidebar
 * would have refused to show this person.
 */
export function hiddenDestinations(
  hidden: readonly string[],
  can: (permission: Permission) => boolean,
): NavItem[] {
  const names = new Set(hidden);
  return NAV_GROUPS.filter((group) => !group.adminOnly && !group.switcherOnly)
    .flatMap((group) => group.items)
    .filter((item) => names.has(item.labelKey) && (!item.permission || can(item.permission)));
}

/**
 * The last row of the sidebar: what the person's own selection hides.
 *
 * Choosing a shorter sidebar should not make a page harder to reach than the
 * full one did, so the rest is one menu away rather than behind Settings.
 */
export function SidebarMore({
  onNavigate,
  collapsed = false,
}: {
  onNavigate?: () => void;
  collapsed?: boolean;
}) {
  const t = useTranslations("nav");
  const { can } = usePermissions();
  const { hiddenNavigation = [] } = useConsolePresentation();
  const items = hiddenDestinations(hiddenNavigation, can);
  if (items.length === 0) return null;
  const label = t("more");
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          // On the rail the word goes, as it does for every other row, and the
          // name moves to the tooltip and the accessible name.
          title={collapsed ? label : undefined}
          aria-label={collapsed ? label : undefined}
          className={cn(
            SIDEBAR_NAV_LINK,
            collapsed ? "touch:min-w-10 w-9 justify-center" : "gap-2.5 px-2.5 text-left",
          )}
        >
          <LayoutGrid className="h-[18px] w-[18px] shrink-0" strokeWidth={1.75} aria-hidden />
          {collapsed ? null : <span className="truncate">{label}</span>}
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent side={collapsed ? "right" : "top"} align="start" className="w-56">
        {items.map((item) => (
          <DropdownMenuItem key={item.href} asChild>
            <Link href={item.href} onClick={onNavigate}>
              <item.icon className="size-4" aria-hidden />
              {t(item.labelKey)}
            </Link>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
