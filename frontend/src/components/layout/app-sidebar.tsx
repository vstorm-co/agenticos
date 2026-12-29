"use client";
import { Spinner } from "@/components/ui/spinner";
import { useRoomsEnabled } from "@/hooks/use-organizations";
import { SidebarPins } from "@/components/explore/catalog";
import { PhoneDestinations } from "@/components/layout/phone-destinations";

/**
 * The primary navigation: a column on the left, present at all times.
 *
 * It replaces a top nav bar, and the reason is not taste. The platform has
 * eleven destinations across four concerns, and a horizontal bar cannot hold
 * them - which is why half of them had ended up behind dropdowns and the other
 * half (Agents, Skills, Activity) had fallen out of the primary nav entirely,
 * reachable only from a mobile drawer nobody opens on a desktop. A column has
 * room to show every destination at once, grouped, with the group label doing
 * the work a dropdown was doing badly.
 *
 * Below `md` it is not rendered here at all: the same links appear in the
 * existing slide-over, because a fixed column is most of a phone screen.
 *
 * What it shows is filtered by permission. That is presentation, never
 * enforcement - the server refuses regardless - but a Viewer given a link to a
 * page that will only refuse them has been told to try something that cannot
 * work. While permissions are loading `can()` answers false, so the sidebar
 * reveals entries rather than briefly offering ones about to disappear.
 */

import { useConsolePresentation } from "@/components/settings/console-experience-provider";
import { useEffect, useRef } from "react";

import { useMenuSidebarToggle } from "@/hooks/use-menu-sidebar-toggle";
import { scrollWithin } from "@/lib/scroll-within";
import Link, { useLinkStatus } from "next/link";
import { usePathname } from "next/navigation";
import { useTranslations } from "next-intl";
import { Check, ChevronRight, PanelLeftClose, PanelLeftOpen } from "lucide-react";

import { NewProjectButton, ProjectRows, ProjectsUnreadDot } from "@/components/layout/project-rows";
import { SidebarMore } from "@/components/layout/sidebar-more";

import { BrandLink } from "@/components/layout/brand-link";
import { pathInCurrentLocale } from "@/lib/locale-routing";
import { stripLocale } from "@/lib/active-route";
import { SIDEBAR_NAV_LINK } from "@/components/ui/control-styles";
import { SidebarSearch } from "@/components/layout/sidebar-search";
import { SidebarShell } from "@/components/layout/sidebar-shell";
import { useResponsiveChatShell } from "./responsive-chat-shell";
import { useMounted } from "@/hooks/use-mounted";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { useMotionReady } from "@/hooks/use-motion-ready";
import { InboxCount } from "@/components/inbox/inbox-count";
import { UnreadChatsCount, UnreadRoomsCount } from "@/components/inbox/unread-count";
import { usePermissions } from "@/hooks/use-permissions";
import { cn } from "@/lib/utils";
import { useSidebarStore } from "@/stores";
import {
  NAV_GROUPS,
  presentedNavigation,
  isActive,
  type NavGroup,
  type NavItem,
} from "@/lib/nav-sections";

export { NAV_GROUPS, isActive, navSectionFor, type NavDomain } from "@/lib/nav-sections";

function NavLink({
  item,
  onNavigate,
  collapsed = false,
}: {
  item: NavItem;
  onNavigate?: () => void;
  collapsed?: boolean;
}) {
  const pathname = usePathname();
  const t = useTranslations("nav");
  // The rail has no row per project, so there the entry stands for them all.
  const active =
    item.exact && !collapsed ? stripLocale(pathname) === item.href : isActive(pathname, item.href);
  const label = t(item.labelKey);

  return (
    <Link
      href={pathInCurrentLocale(pathname, item.href)}
      onClick={onNavigate}
      data-tour={item.dataTour}
      aria-current={active ? "page" : undefined}
      // On the rail the label is the only thing naming this destination, so it
      // moves to `title` and `aria-label` rather than disappearing - a column
      // of eleven unlabelled icons is a column nobody can read.
      title={collapsed ? label : undefined}
      aria-label={collapsed ? label : undefined}
      className={cn(
        SIDEBAR_NAV_LINK,
        collapsed ? "touch:min-w-10 w-10.5 justify-center" : "gap-2 px-3",
      )}
    >
      <NavIcon icon={item.icon} />
      {collapsed ? null : <span className="flex-1 truncate">{label}</span>}
      {item.count === "inbox" && <InboxCount collapsed={collapsed} />}
      {item.count === "chat" && <UnreadChatsCount collapsed={collapsed} />}
      {item.count === "rooms" && <UnreadRoomsCount collapsed={collapsed} />}
      {collapsed && item.labelKey === "allProjects" && <ProjectsUnreadDot />}
      {active && !collapsed && <Check className="phone-choice-check hidden" aria-hidden />}
    </Link>
  );
}

/**
 * The entry's icon, turning while the page it opens is on its way: the click
 * answers where it was made, beside the bar along the top edge.
 */
function NavIcon({ icon: Icon }: { icon: NavItem["icon"] }) {
  const { pending } = useLinkStatus();
  return pending ? (
    <Spinner className="size-[18px] shrink-0" aria-hidden />
  ) : (
    <Icon className="h-[18px] w-[18px] shrink-0" strokeWidth={1.75} aria-hidden />
  );
}

/**
 * The link list on its own, so the desktop column and the mobile slide-over
 * cannot drift into offering different destinations.
 */
export function SidebarNav({
  chatOnly = false,
  embeddedChats = false,
  onNavigate,
  collapsed = false,
}: {
  onNavigate?: () => void;
  collapsed?: boolean;
  chatOnly?: boolean;
  embeddedChats?: boolean;
}) {
  const nav = useRef<HTMLElement>(null);
  const pathname = usePathname();
  useEffect(() => {
    const list = nav.current;
    if (!list) return;
    let touched = false;
    const keep = () => {
      if (touched) return;
      const active = list.querySelector<HTMLElement>('[aria-current="page"]');
      if (active) scrollWithin(active, "nearest", "instant");
    };
    keep();
    // Projects and the setup card arrive after the first render and push the
    // lower groups down, past the current page on a short screen. Keep that page
    // in view as the list grows - or as the card under it takes room from the
    // scroller - until the person scrolls or clicks in it.
    const stop = () => {
      touched = true;
    };
    const grows = new ResizeObserver(keep);
    grows.observe(list);
    if (list.parentElement) grows.observe(list.parentElement);
    const events = ["wheel", "touchstart", "pointerdown", "keydown"] as const;
    for (const name of events) list.addEventListener(name, stop, { passive: true });
    return () => {
      grows.disconnect();
      for (const name of events) list.removeEventListener(name, stop);
    };
  }, [chatOnly, collapsed, pathname]);
  const { can } = usePermissions();
  const roomsEnabled = useRoomsEnabled();
  const t = useTranslations("nav");

  const phone = usePhoneLayout();
  const mounted = useMounted();
  const openGroups = useSidebarStore((state) => state.openGroups);
  const { navigation, ownNavigation = false, problem, retry } = useConsolePresentation();
  const experience = useTranslations("consoleExperience.presentation");
  const common = useTranslations("common");
  if (problem)
    return (
      <div role="alert" className="space-y-2 px-3 py-4 text-sm">
        <p>{experience("loadError")}</p>
        <button type="button" className="text-primary underline underline-offset-4" onClick={retry}>
          {common("retry")}
        </button>
      </div>
    );
  const groups = presentedNavigation(NAV_GROUPS, navigation)
    .map((group) => ({
      ...group,
      items: group.items.filter(
        (item) =>
          (roomsEnabled || item.labelKey !== "rooms") &&
          (!chatOnly ||
            (!embeddedChats && item.labelKey === "chat") ||
            item.labelKey === "rooms" ||
            item.labelKey === "inbox") &&
          (!item.permission || can(item.permission)),
      ),
    }))
    .filter((group) => !group.switcherOnly && !group.adminOnly && group.items.length > 0);
  // The page you are on is never hidden behind a folded heading. The stored
  // choice is read only after mount, for the same hydration reason as the rail.
  const isOpen = (group: NavGroup) =>
    !group.collapsible ||
    group.items.some((item) => isActive(pathname, item.href)) ||
    (mounted && openGroups.includes(group.labelKey ?? "main"));
  // The rail is the short list: the daily destinations and the page you are on.
  // Everything else waits in its one More menu, under the column's headings.
  const onRail = (item: NavItem) => item.rail === true || isActive(pathname, item.href);
  const shown = groups.flatMap((group) => group.items).filter(onRail);
  const rest = groups.flatMap((group) => group.items).filter((item) => !onRail(item));
  // The full column is short too, until somebody picks their own entries: what a
  // person opens most days, the page they are on, and the rest under More.
  const short = !ownNavigation && !chatOnly;
  const inColumn = (item: NavItem) => item.column === true || onRail(item);
  const column = short ? shortColumn(groups, inColumn) : groups;
  const waiting = short
    ? groups.flatMap((group) => group.items).filter((item) => !inColumn(item))
    : [];

  // More on a phone: the pages as tiles, since the bar already holds the daily three.
  if (phone && !collapsed && !chatOnly)
    return (
      <nav ref={nav} aria-label={t("primary")} className="px-3 py-3">
        <PhoneDestinations groups={groups} everything={ownNavigation} onNavigate={onNavigate} />
      </nav>
    );

  return (
    <nav
      ref={nav}
      aria-label={t("primary")}
      // On a touch screen a folded heading is already a 40px row; the gap on
      // top of it spaced headings 54px apart against 42px links.
      className={cn(
        "touch:gap-0 flex flex-col gap-3",
        chatOnly ? "shrink-0 pb-2" : "py-3",
        collapsed ? "items-center px-2" : "px-3",
      )}
    >
      {collapsed ? (
        <div className="flex flex-col items-center gap-0.5">
          {shown.map((item) => (
            <NavLink key={item.href} item={item} onNavigate={onNavigate} collapsed />
          ))}
          <SidebarMore
            onNavigate={onNavigate}
            collapsed
            waiting={rest.map((item) => item.labelKey)}
          />
        </div>
      ) : (
        <>
          {column.map((group) => (
            <NavGroupBlock
              key={group.labelKey ?? "main"}
              group={group}
              open={isOpen(group)}
              onNavigate={onNavigate}
            />
          ))}
          {!chatOnly && (
            <SidebarMore onNavigate={onNavigate} waiting={waiting.map((item) => item.labelKey)} />
          )}
        </>
      )}
    </nav>
  );
}

/**
 * The groups with only their everyday entries. What is left of the groups people
 * visit rarely joins Build, so one entry does not carry a heading of its own.
 */
function shortColumn(groups: NavGroup[], inColumn: (item: NavItem) => boolean): NavGroup[] {
  const own = groups.filter((group) => group.labelKey === null || group.labelKey === "projects");
  const items = groups.filter((group) => !own.includes(group)).flatMap((group) => group.items);
  const build = NAV_GROUPS.find((group) => group.labelKey === "build");
  return [
    ...own,
    ...(build ? [{ ...build, collapsible: false, items: items.filter(inColumn) }] : []),
  ].filter((group) => group.items.length > 0);
}

function NavGroupBlock({
  group,
  open,
  onNavigate,
}: {
  group: NavGroup;
  open: boolean;
  onNavigate?: () => void;
}) {
  const t = useTranslations("nav");
  const pathname = usePathname();
  const toggleGroup = useSidebarStore((state) => state.toggleGroup);
  const key = group.labelKey ?? "main";
  const holdsActive = group.items.some((item) => isActive(pathname, item.href));

  return (
    <div className="flex flex-col gap-0.5">
      {group.labelKey &&
        (group.collapsible ? (
          <button
            type="button"
            onClick={() => toggleGroup(key)}
            disabled={holdsActive}
            aria-expanded={open}
            className="text-muted-foreground hover:text-foreground disabled:hover:text-muted-foreground touch:min-h-10 flex h-7 items-center gap-1 rounded-md px-3 text-left text-xs font-medium transition-colors disabled:cursor-default"
          >
            <span className="flex-1">{t(group.labelKey)}</span>
            <ChevronRight
              className={cn(
                "size-3.5 transition-transform duration-[var(--duration-fast)]",
                open && "rotate-90",
              )}
              aria-hidden
            />
          </button>
        ) : (
          <div className="text-muted-foreground touch:min-h-10 flex h-7 items-center pr-1 pl-3 text-xs font-medium">
            <span className="flex-1">{t(group.labelKey)}</span>
            {key === "projects" && <NewProjectButton onNavigate={onNavigate} />}
          </div>
        ))}
      {key === "projects" && <ProjectRows onNavigate={onNavigate} />}
      <div
        className="sidebar-group-content"
        data-open={open || undefined}
        inert={!open}
        aria-hidden={!open || undefined}
      >
        <div className="sidebar-group-links flex min-h-0 flex-col gap-0.5">
          {group.items.map((item) => (
            <NavLink key={item.href} item={item} onNavigate={onNavigate} />
          ))}
          {group.items.some((item) => item.labelKey === "explore") && (
            <SidebarPins onNavigate={onNavigate} />
          )}
        </div>
      </div>
    </div>
  );
}

/**
 * Whether the column is drawn as icons. Too narrow for it at all, it is always
 * a rail that opens as a drawer; where the chat prefers the rail, the chat's
 * own remembered choice decides; everywhere else the stored preference does.
 */
export function navigationCollapsed({
  automatic,
  preferRail,
  stored,
  chatExpanded,
}: {
  automatic: boolean;
  preferRail: boolean;
  stored: boolean;
  chatExpanded: boolean;
}): boolean {
  if (automatic) return true;
  return preferRail ? !chatExpanded : stored;
}

export function AppSidebar() {
  const responsive = useResponsiveChatShell();
  const t = useTranslations("nav");
  // The stored value only after mount. `persist` reads `localStorage`
  // synchronously, so the browser's first render already knows the column was
  // collapsed while the server rendered it expanded - two different trees,
  // which React reports as a hydration mismatch and repairs by rebuilding.
  // Both first renders agree on "expanded" now, and the rail arrives one
  // render later. The width transition waits for the first painted frame, so
  // that arrival is a jump rather than an animation somebody watches on every
  // reload, while a collapse somebody makes - or the chat's own, on arriving
  // there - slides.
  const mounted = useMounted();
  const motionReady = useMotionReady();
  const stored = useSidebarStore((state) => state.isCollapsed);
  const chatExpanded = useSidebarStore((state) => state.chatNavigationExpanded);
  const automatic = responsive?.collapseNavigation ?? false;
  const preferRail = responsive?.preferNavigationRail ?? false;
  const collapsed = mounted && navigationCollapsed({ automatic, preferRail, stored, chatExpanded });
  const toggleCollapsed = useSidebarStore((state) => state.toggleCollapsed);
  const toggleChatNavigation = useSidebarStore((state) => state.toggleChatNavigation);
  useMenuSidebarToggle(automatic, preferRail);
  const phone = usePhoneLayout();
  if (phone) return null;
  const collapseControl = (
    <button
      type="button"
      onClick={
        automatic
          ? useSidebarStore.getState().open
          : preferRail
            ? toggleChatNavigation
            : toggleCollapsed
      }
      aria-label={collapsed ? t("expandSidebar") : t("collapseSidebar")}
      aria-expanded={!collapsed}
      title={collapsed ? t("expandSidebar") : t("collapseSidebar")}
      className="pressable-icon text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-ring touch-hit flex h-9 w-9 shrink-0 items-center justify-center rounded-lg transition-colors outline-none focus-visible:ring-2"
    >
      {collapsed ? (
        <PanelLeftOpen className="size-[18px]" strokeWidth={1.75} aria-hidden />
      ) : (
        <PanelLeftClose className="size-[18px]" strokeWidth={1.75} aria-hidden />
      )}
    </button>
  );

  return (
    // `bg-sidebar`, a surface of its own, where this used to be `bg-card/55`
    // over a blur. Translucency put the column's apparent depth at the mercy of
    // whatever was behind it - it read as one shade over the page and another
    // over a card scrolled underneath - and the blur cost a compositor layer
    // the width of the window on every scroll. A token is one colour, it is the
    // navigation surface in both themes, and a deployment can
    // retheme it.
    <aside
      data-app-sidebar
      data-collapsed={collapsed ? "" : undefined}
      className={cn(
        "bg-sidebar hidden shrink-0 md:flex md:flex-col",
        motionReady && !automatic && "sidebar-width-motion",
        collapsed ? "w-17" : "w-64",
      )}
    >
      {/* Native macOS window controls need their own draggable row, including
          when the navigation is collapsed. Hidden on every other surface. */}
      <div aria-hidden className="macos-window-controls" data-tauri-drag-region />
      {/* The brand heads the column because there is no top bar above `md` for
          it to head instead, and the collapse control sits beside it: the one
          control that is about the column rather than about anything in it,
          on the column's own title bar - where every editor and console with a
          collapsible panel puts one. Search shares this title bar and leaves the
          rail, where its shortcut still opens it. */}
      {/* In the desktop app this row also drags the window. "deep", so its
          empty space drags and its controls still click -
          Tauri's drag script skips buttons and links on its own. */}
      <div
        data-titlebar
        data-tauri-drag-region="deep"
        className={cn(
          "flex shrink-0 items-center",
          collapsed ? "justify-center px-2 py-2" : "h-14 gap-1 px-3",
        )}
      >
        {!collapsed && (
          <>
            <div className="min-w-0 flex-1">
              <BrandLink />
            </div>
            <SidebarSearch />
          </>
        )}
        {collapseControl}
      </div>
      <SidebarShell collapsed={collapsed}>
        <SidebarNav collapsed={collapsed} />
      </SidebarShell>
    </aside>
  );
}
