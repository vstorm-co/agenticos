"use client";

import { useRoomsEnabled } from "@/hooks/use-organizations";
import Link from "next/link";
import { Ellipsis } from "lucide-react";
import { useTranslations } from "next-intl";

import { useConsolePresentation } from "@/components/settings/console-experience-provider";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { SIDEBAR_NAV_LINK } from "@/components/ui/control-styles";
import { usePermissions } from "@/hooks/use-permissions";
import { NAV_GROUPS, type NavItem } from "@/lib/nav-sections";
import { cn } from "@/lib/utils";
import type { Permission } from "@/types/permissions";

/** One of the sidebar's groups, holding only what the person's selection hides. */
export interface HiddenGroup {
  /** The group's heading in the full sidebar; null for the unnamed first group. */
  labelKey: string | null;
  items: NavItem[];
}

/**
 * The hidden destinations a person may open, under the sidebar's own headings
 * and in its order.
 *
 * The same two filters the sidebar applies - the groups it draws and the
 * permission each entry needs - so More never offers a page the full sidebar
 * would have refused to show this person. A group with nothing hidden is left out.
 * The rail adds the entries `waiting` for want of room there.
 */
export function hiddenDestinations(
  hidden: readonly string[],
  can: (permission: Permission) => boolean,
  waiting: readonly string[] = [],
): HiddenGroup[] {
  const names = new Set([...hidden, ...waiting]);
  return NAV_GROUPS.filter((group) => !group.adminOnly && !group.switcherOnly)
    .map((group) => ({
      labelKey: group.labelKey,
      items: group.items.filter(
        (item) => names.has(item.labelKey) && (!item.permission || can(item.permission)),
      ),
    }))
    .filter((group) => group.items.length > 0);
}

/**
 * The last row of the sidebar: what the person's own selection hides.
 *
 * Choosing a shorter sidebar should not make a page harder to reach than the
 * full one did, so the rest is one menu away rather than behind Settings. The rail
 * keeps every page outside its short list here too.
 */
export function SidebarMore({
  onNavigate,
  collapsed = false,
  waiting,
}: {
  onNavigate?: () => void;
  collapsed?: boolean;
  /** Entries the rail or the phone's tiles leave out, offered only here. */
  waiting?: readonly string[];
}) {
  const t = useTranslations("nav");
  const { can } = usePermissions();
  const roomsEnabled = useRoomsEnabled();
  const { hiddenNavigation = [] } = useConsolePresentation();
  const groups = hiddenDestinations(
    hiddenNavigation.filter((name) => roomsEnabled || name !== "rooms"),
    can,
    waiting?.filter((name) => roomsEnabled || name !== "rooms"),
  );
  if (groups.length === 0) return null;
  const label = t("more");
  const sections = groups.filter((group) => group.labelKey !== null);
  const wide = sections.length > 1 && sections.flatMap((group) => group.items).length > 7;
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
            "data-[state=open]:bg-accent data-[state=open]:text-foreground",
            collapsed ? "touch:min-w-10 w-10.5 justify-center" : "gap-2 px-3 text-left",
          )}
        >
          <Ellipsis className="h-[18px] w-[18px] shrink-0" strokeWidth={1.75} aria-hidden />
          {collapsed ? null : <span className="truncate">{label}</span>}
        </button>
      </DropdownMenuTrigger>
      {/* Flow whole sections down each column, in the same order as keyboard
          navigation. Keep the height limit on the outer scroller so a short
          window never pushes links into a third, off-screen column. */}
      <DropdownMenuContent
        side="right"
        align="end"
        sideOffset={16}
        collisionPadding={12}
        className={cn("w-64 scrollbar-thin p-2", wide && "md:w-[28rem]")}
      >
        <div
          className={cn(
            wide && "md:columns-2 md:gap-4 md:[column-rule:1px_solid_var(--color-border)]",
          )}
        >
          {groups.map((group) => (
            <DropdownMenuGroup
              key={group.labelKey ?? "main"}
              className={cn(
                "break-inside-avoid-column",
                group.labelKey === null &&
                  "border-border [column-span:all] not-only:mb-1 not-only:border-b not-only:pb-2",
              )}
            >
              {group.labelKey !== null && (
                <DropdownMenuLabel className="pt-2 pb-1">{t(group.labelKey)}</DropdownMenuLabel>
              )}
              {group.items.map((item) => (
                <DropdownMenuItem
                  key={item.href}
                  asChild
                  className="min-h-8 gap-2 rounded-lg py-1.5"
                >
                  <Link href={item.href} onClick={onNavigate}>
                    <item.icon className="text-muted-foreground size-4" aria-hidden />
                    <span className="min-w-0 wrap-anywhere">{t(item.labelKey)}</span>
                  </Link>
                </DropdownMenuItem>
              ))}
            </DropdownMenuGroup>
          ))}
        </div>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
