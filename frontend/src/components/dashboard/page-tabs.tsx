"use client";

import {
  Dialog,
  DialogContent,
  DialogTrigger,
  DialogHeader,
  DialogClose,
  DialogTitle,
} from "@/components/ui/dialog";
import { useTabIndicator } from "@/components/ui/use-tab-indicator";
import { TAB_TRIGGER } from "@/components/ui/control-styles";

import { useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { Check, ChevronDown, type LucideIcon } from "lucide-react";
import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui";

import { PhoneResourceIcon, PhoneResourceRow } from "@/components/ui/phone-resource-row";
import { SCROLL_FADE, useScrollFade } from "@/components/ui/scroll-fade";
import { BackLink } from "@/components/layout/back-link";
import { ROUTES } from "@/lib/constants";
import { useShell } from "@/hooks/use-shell";
import { isDesktopShell } from "@/lib/desktop/shell";
import { useActiveRoute } from "@/lib/active-route";
import { cn } from "@/lib/utils";

/** Keep the sheet title and the page behind it still, even in landscape. */
function revealCurrentSection(nav: HTMLElement | null) {
  const active = nav?.querySelector('[aria-current="page"]');
  if (!nav || !active) return;
  const list = nav.getBoundingClientRect();
  const row = active.getBoundingClientRect();
  if (row.bottom > list.bottom || row.top < list.top) {
    nav.scrollTop += row.top - list.top - (list.height - row.height) / 2;
  }
}

const ROUND_BACK =
  "bg-card hover:bg-control flex size-11 shrink-0 items-center justify-center rounded-full [&>svg]:size-5 rtl:[&>svg]:rotate-180";

/** Older WebViews cannot read the previous navigation entry. Keep the
 * section trail as a fallback until the settings layout unmounts. */
function SectionBack({ href, first }: { href: string; first: string }) {
  const t = useTranslations("common");
  const [trail, setTrail] = useState([href]);
  if (trail.at(-1) !== href) {
    const index = trail.indexOf(href);
    setTrail(index < 0 ? [...trail, href] : trail.slice(0, index + 1));
  }
  return (
    <BackLink
      phone
      label={t("back")}
      href={trail.at(-2) ?? (first === href ? ROUTES.DASHBOARD : first)}
      className={ROUND_BACK}
    />
  );
}

export interface PageTab {
  /**
   * A key in the `nav` namespace, not the word itself.
   *
   * A module-level table cannot call a translator, so it holds the key and the
   * component translates at the point of use - the same shape `NAV_GROUPS`
   * uses. It held the English instead until #425, which rendered the whole
   * `/settings` and `/admin` tab rows in English under every locale while the
   * catalog already had every one of these words.
   */
  labelKey: string;
  /** Related routes represented by this tab, while retaining their own URLs. */
  matchHrefs?: readonly string[];
  href: string;
  icon?: LucideIcon;
  /** Match only the exact path (use for index/overview tabs). */
  exact?: boolean;
  tour?: string;
  indicator?: ReactNode;
  descriptionId?: string;
  /** Select a tab in place; the link still opens its URL in a new tab. */
  onActivate?: () => void;
  /** A tab for the desktop app's own settings, left out of the row in a browser and on a phone. */
  shellOnly?: boolean;
}

/** The sections as a page of their own, for a phone. */
export function PageTabIndex({ tabs }: { tabs: readonly PageTab[] }) {
  const t = useTranslations("nav");
  const shell = useShell();
  return (
    <ul className="space-y-2">
      {tabs
        .filter((tab) => !tab.shellOnly || isDesktopShell(shell))
        .map((tab) => (
          <li key={tab.href}>
            <PhoneResourceRow
              name={t(tab.labelKey)}
              href={tab.href}
              data-tour={tab.tour}
              avatar={<PhoneResourceIcon>{tab.icon && <tab.icon />}</PhoneResourceIcon>}
            />
          </li>
        ))}
    </ul>
  );
}

/**
 * Flat, underline-style horizontal tabs that sit under a PageHeader and replace
 * nested left sidebars. The active state is a bottom border on the tab itself
 * (not an absolutely-positioned bar) so the horizontal scroll container never
 * produces a stray vertical scrollbar. The scrollbar is hidden; tabs scroll
 * horizontally only when they overflow. Dense sections default to a menu;
 * a vertical section index uses the same links on desktop and a menu on phones.
 */
export function PageTabs({
  tabs: allTabs,
  className,
  overflow = "menu",
  layout = "horizontal",
  activeHref: selectedHref,
  ariaLabel,
  phoneIndex = false,
  indexHref,
}: {
  phoneIndex?: boolean;
  /** The page that lists these sections on a phone; Back leads there. */
  indexHref?: string;
  tabs: readonly PageTab[];
  className?: string;
  /** Keep the section index visible as a scrollable strip at every screen size. */
  overflow?: "menu" | "scroll" | "compact";
  layout?: "horizontal" | "vertical";
  /** Query-backed tabs can name the active entry without changing path matching elsewhere. */
  activeHref?: string;
  ariaLabel?: string;
}) {
  const shell = useShell();
  const routeActive = useActiveRoute();
  const isActive = (href: string, exact?: boolean) => {
    if (selectedHref !== undefined) return href === selectedHref;
    const tab = allTabs.find((item) => item.href === href);
    return (
      routeActive(href, exact) ||
      (tab?.matchHrefs?.some((alias) => routeActive(alias, exact)) ?? false)
    );
  };
  const tabs = isDesktopShell(shell)
    ? allTabs
    : allTabs.filter((tab) => !tab.shellOnly || isActive(tab.href, tab.exact));
  const t = useTranslations("nav");
  const tc = useTranslations("common");
  const strip = useRef<HTMLElement>(null);
  const activeTab = tabs.find((tab) => isActive(tab.href, tab.exact)) ?? tabs[0];
  const activeHref = activeTab?.href;
  const vertical = layout === "vertical";
  const many = vertical || overflow === "compact" || (overflow === "menu" && tabs.length > 4);
  const sectionMenu = !vertical && overflow === "menu" && tabs.length > 6;
  useScrollFade(strip);
  useTabIndicator(strip);

  // On a phone the strip is wider than the screen, and a tab past its edge -
  // API, opened from a link - was active but out of sight. Centre it, moving
  // only the strip, never the page. Permissions can add tabs before it after mount.
  useEffect(() => {
    if (vertical) return;
    const nav = strip.current;
    const active = nav?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!nav || !active) return;
    const centre = () => {
      nav.scrollLeft = active.offsetLeft - (nav.clientWidth - active.offsetWidth) / 2;
    };
    centre();
    const resize = new ResizeObserver(centre);
    resize.observe(nav);
    return () => resize.disconnect();
  }, [activeHref, tabs.length, vertical]);

  return (
    <div className={cn(className)}>
      {many && activeTab && (
        <div className={sectionMenu ? "w-full md:w-64" : "md:hidden"}>
          {phoneIndex ? (
            <div className="flex items-center gap-2">
              {indexHref ? (
                <BackLink phone label={t("settings")} href={indexHref} className={ROUND_BACK} />
              ) : (
                <SectionBack href={activeTab.href} first={tabs[0]?.href ?? activeTab.href} />
              )}
              <Dialog>
                <DialogTrigger asChild>
                  <Button
                    variant="outline"
                    className="min-h-14 min-w-0 flex-1 justify-start gap-3 text-start whitespace-normal"
                    data-phone-index
                    aria-label={tc("chooseSection", { section: t(activeTab.labelKey) })}
                  >
                    {activeTab.icon && (
                      <span className="bg-muted grid size-9 shrink-0 place-items-center rounded-xl">
                        <activeTab.icon aria-hidden className="size-[18px]" />
                      </span>
                    )}
                    <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                      {t(activeTab.labelKey)}
                    </span>
                    <ChevronDown className="text-muted-foreground ms-auto shrink-0" aria-hidden />
                  </Button>
                </DialogTrigger>
                <DialogContent
                  aria-describedby={undefined}
                  className="flex flex-col overflow-hidden"
                >
                  <DialogHeader>
                    <DialogTitle>{ariaLabel ?? t(activeTab.labelKey)}</DialogTitle>
                  </DialogHeader>
                  <nav
                    ref={revealCurrentSection}
                    className="phone-settings-index min-h-0 overflow-y-auto overscroll-contain"
                    aria-label={ariaLabel}
                  >
                    {tabs.map((tab) => (
                      <DialogClose key={tab.href} asChild>
                        <Link
                          className="active:bg-accent flex min-h-13 items-center gap-3 px-3 py-1.5 text-base leading-5 font-medium"
                          href={tab.href}
                          aria-current={tab === activeTab ? "page" : undefined}
                          aria-describedby={tab.descriptionId}
                          data-tour={tab.tour}
                        >
                          {tab.icon && (
                            <span className="bg-background/70 grid size-9 shrink-0 place-items-center rounded-xl">
                              <tab.icon className="text-muted-foreground size-[18px]" aria-hidden />
                            </span>
                          )}
                          {t(tab.labelKey)}
                          {tab === activeTab && <Check className="ms-auto size-4" aria-hidden />}
                        </Link>
                      </DialogClose>
                    ))}
                  </nav>
                </DialogContent>
              </Dialog>
            </div>
          ) : (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="outline"
                  className="h-auto min-h-11 w-full justify-start text-start whitespace-normal md:min-h-9"
                  aria-label={tc("chooseSection", { section: t(activeTab.labelKey) })}
                >
                  {activeTab.icon && <activeTab.icon aria-hidden />}
                  {t(activeTab.labelKey)}
                  <ChevronDown className="ml-auto" aria-hidden />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent
                align="start"
                className="max-h-[var(--radix-dropdown-menu-content-available-height)] w-[var(--radix-dropdown-menu-trigger-width)] overflow-y-auto"
              >
                {tabs.map((tab) => {
                  const active = isActive(tab.href, tab.exact);
                  return (
                    <DropdownMenuItem
                      key={tab.href}
                      asChild
                      textValue={t(tab.labelKey)}
                      className="touch:min-h-11"
                    >
                      <Link
                        href={tab.href}
                        aria-current={active ? "page" : undefined}
                        aria-describedby={tab.descriptionId}
                        data-tour={tab.tour}
                      >
                        {tab.icon && <tab.icon aria-hidden />}
                        {t(tab.labelKey)}
                        {active && overflow === "compact" && (
                          <Check className="ms-auto shrink-0" aria-hidden />
                        )}
                      </Link>
                    </DropdownMenuItem>
                  );
                })}
              </DropdownMenuContent>
            </DropdownMenu>
          )}
        </div>
      )}
      <nav
        ref={strip}
        aria-label={ariaLabel}
        data-tab-indicator={vertical ? "pill" : "line"}
        className={cn(
          "relative flex min-w-0 [scrollbar-width:none] gap-0.5 overflow-x-auto overscroll-x-contain [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden",
          !vertical && SCROLL_FADE,
          vertical && "mb-0 flex-col overflow-visible",
          many && "hidden md:flex",
          sectionMenu && "md:hidden",
        )}
      >
        {tabs.map((tab) => {
          const active = isActive(tab.href, tab.exact);
          return (
            <Link
              key={tab.href}
              href={tab.href}
              aria-current={active ? "page" : undefined}
              aria-describedby={tab.descriptionId}
              data-tour={tab.tour}
              data-preserve-drafts={tab.onActivate ? "" : undefined}
              onClick={
                tab.onActivate
                  ? (event) => {
                      if (
                        event.defaultPrevented ||
                        event.button !== 0 ||
                        event.metaKey ||
                        event.ctrlKey ||
                        event.shiftKey ||
                        event.altKey
                      )
                        return;
                      event.preventDefault();
                      tab.onActivate?.();
                    }
                  : undefined
              }
              className={cn(
                TAB_TRIGGER,
                "focus-visible:-outline-offset-2",
                active
                  ? "bg-accent text-foreground"
                  : "text-muted-foreground hover:text-foreground",
                vertical && "justify-start",
              )}
            >
              {tab.icon && <tab.icon className="h-4 w-4" aria-hidden />}
              {t(tab.labelKey)}
              {tab.indicator}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
