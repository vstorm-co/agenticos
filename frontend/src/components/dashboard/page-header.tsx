"use client";

import Link from "next/link";
import { ChevronRight, MoreHorizontal, X, type LucideIcon } from "lucide-react";
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
  type Ref,
} from "react";
import { Button } from "@/components/ui/button";

import { PageMenuDropdown, PageMenuRows, presentEntries, type PageMenuEntries } from "./page-menu";

import { PageHelp } from "@/components/onboarding/page-help";
import { cn } from "@/lib/utils";
import { useTranslations } from "next-intl";

/** The phone menu keeps this far from the screen's start. */
const SCREEN_EDGE = 8;

/**
 * Every action in the phone menu is one row: the same height and padding, its
 * icon in the same column, whether it came in as a page's button or as a menu
 * entry. Inline content (a colour picker) keeps its own controls.
 */
const PHONE_MENU_ROWS = [
  "max-md:[&_:is(button,a):not([data-menu-content]_*)]:w-full",
  "max-md:[&_:is(button,a):not([data-menu-content]_*)]:h-auto",
  "max-md:[&_:is(button,a):not([data-menu-content]_*)]:min-h-11",
  "max-md:[&_:is(button,a):not([data-menu-content]_*)]:justify-start",
  "max-md:[&_:is(button,a):not([data-menu-content]_*)]:gap-2",
  "max-md:[&_:is(button,a):not([data-menu-content]_*)]:rounded-xl",
  "max-md:[&_:is(button,a):not([data-menu-content]_*)]:px-2.5",
  "max-md:[&_:is(button,a):not([data-menu-content]_*)]:py-2",
  "max-md:[&_:is(button,a):not([data-menu-content]_*)]:text-left",
  "max-md:[&_:is(button,a):not([data-menu-content]_*)]:text-[13px]",
  "max-md:[&_:is(button,a):not([data-menu-content]_*)]:border-0",
  "max-md:[&_:is(button,a):not([data-menu-content]_*)]:bg-transparent",
  "max-md:[&_:is(button,a):not([data-menu-content]_*)]:shadow-none",
].join(" ");

/** Who may open the thing on the page: drawn as a mark on its icon, named on hover. */
export interface PageAccess {
  icon: LucideIcon;
  label: string;
}

export interface Crumb {
  label: string;
  href?: string;
}

interface PageHeaderProps {
  title: ReactNode;
  /**
   * The title as plain words, where `title` holds more than them: what the
   * phone's top bar shows once the heading has scrolled up under it.
   */
  compactTitle?: string;
  /** A resource mark or picker beside the heading, outside its accessible name. */
  icon?: ReactNode;
  /**
   * Who the thing is for (private, a department, the organization), as a small
   * mark on the corner of `icon`: a fact about it, not a status, so it takes no
   * room in the title's line.
   */
  access?: PageAccess;
  description?: ReactNode;
  /** Live summaries remain visible; explanatory introductions live in contextual help. */
  descriptionMode?: "help" | "summary";
  /**
   * What the page is for, in its info mark, where `description` is not that:
   * a live summary, or a layout's pages that have no description of their own.
   */
  help?: ReactNode;
  /** Breadcrumb trail (last item is the current page; omit href on it). */
  breadcrumbs?: Crumb[];
  /** Right-aligned actions (buttons, etc.). */
  actions?: ReactNode;
  /**
   * Secondary commands: plain buttons, inline on a desktop and rows of the one
   * ⋯ menu on a phone. Never a dropdown or a "…" of its own - a menu inside
   * the phone's menu opened a third one over it. Rarely used actions go in
   * `menu`.
   */
  secondaryActions?: ReactNode;
  /**
   * The page's rarely used actions (details, export, archive, delete), as
   * data: a "…" dropdown after the secondary actions on a desktop, and on a
   * phone the same entries under them in the one flat ⋯ menu, parted by a
   * separator.
   */
  menu?: PageMenuEntries;
  /** The desktop "…" trigger, for returning focus to it after a dialog. */
  menuTriggerRef?: Ref<HTMLButtonElement>;
  /** A walkthrough anchor on the desktop "…" trigger. */
  menuTour?: string;
  /** State of the thing on the page (status pills), set above the actions. */
  badges?: ReactNode;
  className?: string;
}

/**
 * The single page-header used across the whole dashboard. Keeps title/description/
 * actions/breadcrumbs consistent and theme-aware. The parent owns outer spacing.
 */
export function PageHeader({
  title,
  compactTitle,
  icon,
  access,
  description,
  descriptionMode = "help",
  help,
  breadcrumbs,
  actions,
  secondaryActions,
  menu,
  menuTriggerRef,
  menuTour,
  badges,
  className,
}: PageHeaderProps) {
  const menuEntries = presentEntries(menu);
  const helpAfterSummary = Boolean(description) && descriptionMode === "summary";
  const folded = Boolean(secondaryActions) || menuEntries.length > 0;
  const t = useTranslations("dashboard");
  const [secondaryOpen, setSecondaryOpen] = useState(false);
  const [summaryOpen, setSummaryOpen] = useState(false);
  const secondaryId = useId();
  const inside = useRef(new WeakSet<PointerEvent>());
  const secondaryButton = useRef<HTMLButtonElement>(null);
  const secondaryPanel = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const panel = secondaryPanel.current;
    if (!panel) return;
    panel.style.translate = "";
    const box = panel.getBoundingClientRect();
    // Anchored to the actions' end, the menu ran off the screen's start when
    // the actions wrapped under a long title and that end sat near the edge.
    if (secondaryOpen && box.width > 0 && box.left < SCREEN_EDGE) {
      panel.style.translate = `${SCREEN_EDGE - box.left}px 0`;
    }
  }, [secondaryOpen]);
  useEffect(() => {
    if (process.env.NODE_ENV === "production") return;
    if (secondaryPanel.current?.querySelector('[aria-haspopup="menu"]')) {
      // i18n-exempt: developer error for invalid composition, not interface copy
      console.error(
        "PageHeader: a menu inside secondaryActions nests on a phone; pass it as `menu`.",
      );
    }
  });
  useEffect(() => {
    if (!secondaryOpen) return;
    const outside = (event: PointerEvent) => {
      if (!inside.current.has(event)) setSecondaryOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !event.defaultPrevented) {
        setSecondaryOpen(false);
        secondaryButton.current?.focus();
      }
    };
    window.addEventListener("pointerdown", outside);
    window.addEventListener("keydown", escape);
    return () => {
      window.removeEventListener("pointerdown", outside);
      window.removeEventListener("keydown", escape);
    };
  }, [secondaryOpen]);
  return (
    <div
      className={cn("shrink-0", className)}
      onPointerDownCapture={(event) => {
        // A menu portalled out of the header still belongs to it. Keep its anchor
        // visible until the tap finishes, when the menu can handle the selection.
        if (secondaryOpen) inside.current.add(event.nativeEvent);
      }}
    >
      {breadcrumbs && breadcrumbs.length > 0 && (
        <nav aria-label={t("breadcrumb")} className="mb-1 sm:mb-2">
          <ol className="text-muted-foreground flex flex-wrap items-center gap-1.5 text-xs">
            {breadcrumbs.map((c, i) => {
              const last = i === breadcrumbs.length - 1;
              return (
                <li key={`${c.label}-${i}`} className="flex items-center gap-1.5">
                  {c.href && !last ? (
                    <Link
                      href={c.href}
                      className="hover:text-foreground touch:min-h-8 focus-visible:outline-ring inline-flex items-center rounded-md transition-colors focus-visible:outline-2 focus-visible:outline-offset-2"
                    >
                      {c.label}
                    </Link>
                  ) : (
                    <span
                      aria-current={last ? "page" : undefined}
                      className={cn(last && "text-foreground font-medium")}
                    >
                      {c.label}
                    </span>
                  )}
                  {!last && <ChevronRight className="h-3 w-3 shrink-0 opacity-50" aria-hidden />}
                </li>
              );
            })}
          </ol>
        </nav>
      )}

      {/* Keep the primary actions beside the title; wrap naturally on a narrow screen. */}
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-2 sm:gap-x-6 sm:gap-y-3">
        <div className="min-w-0 flex-1 basis-auto">
          {/* The name, its help and the facts about it (a status, a record
              count) share one line, wrapping only when the width runs out:
              stacked, they and a summary took three rows above the content. */}
          <div className="flex min-h-9 flex-wrap items-center gap-x-2 gap-y-1 sm:gap-x-3">
            <div className="flex min-w-0 items-center gap-2 sm:gap-3">
              {icon && access ? (
                <span className="relative inline-flex shrink-0">
                  {icon}
                  <AccessMark access={access} className="absolute -right-1.5 -bottom-1.5" />
                </span>
              ) : (
                icon
              )}
              <h1
                data-compact-title={compactTitle}
                className="console-page-title text-foreground min-w-0"
              >
                {title}
              </h1>
              {access && !icon && <AccessMark access={access} />}
              {!helpAfterSummary && (
                <PageHelp description={descriptionMode === "help" ? (description ?? help) : help} />
              )}
            </div>
            {badges && (
              <div
                role="group"
                aria-label={t("pageStatus")}
                className="flex flex-wrap items-center gap-2 whitespace-nowrap"
              >
                {badges}
              </div>
            )}
          </div>
        </div>
        {/* Under the title and its actions on every width: on a phone a lone
            action after the summary took a row of its own. One line, its
            whole text on hover: a long summary pushed the first record below
            the fold; a tap shows the rest. The clamp is visual only, so a
            screen reader still reads the whole summary. */}
        {helpAfterSummary && (
          // The page's help closes the summary it explains, leaving the title's
          // line to the name alone.
          <div className="order-2 -mt-1 flex basis-full items-center gap-1.5 sm:-mt-2">
            <p
              className={cn(
                "text-muted-foreground min-w-0 text-[13px] leading-5",
                !summaryOpen && "line-clamp-1 cursor-pointer",
              )}
              title={summaryOpen || typeof description !== "string" ? undefined : description}
              onClick={() => setSummaryOpen(true)}
            >
              {description}
            </p>
            <PageHelp description={help} />
          </div>
        )}
        {/* Wrapped on a phone: scrolled sideways, the Builder's last actions
            sat past the screen's edge with nothing saying they were there. */}
        <div
          className={cn(
            "page-actions relative order-1 flex w-auto max-w-full min-w-0 flex-wrap items-center gap-2 md:justify-end",
          )}
        >
          {folded && (
            <>
              <Button
                ref={secondaryButton}
                type="button"
                variant="outline"
                size="icon"
                // After the primary action, where a menu's button is looked for.
                className="max-md:order-last max-md:size-11 md:hidden"
                aria-label={t("morePageActions")}
                aria-expanded={secondaryOpen}
                data-state={secondaryOpen ? "active" : "inactive"}
                aria-controls={secondaryId}
                data-tour="page-secondary-actions"
                onClick={() => setSecondaryOpen(!secondaryOpen)}
              >
                {secondaryOpen ? <X aria-hidden /> : <MoreHorizontal aria-hidden />}
              </Button>
              <div
                ref={secondaryPanel}
                id={secondaryId}
                data-secondary-actions
                // A menu under "…" on a phone, not a second grid of full-size
                // buttons. It stays mounted while closed, so a dialog one of these
                // controls opens is not unmounted with it.
                className={cn(
                  "md:contents",
                  "max-md:bg-popover max-md:border-border max-md:absolute max-md:top-full max-md:right-0 max-md:z-30 max-md:mt-1.5 max-md:flex max-md:max-h-[70dvh] max-md:w-60 max-md:flex-col max-md:gap-0.5 max-md:overflow-y-auto max-md:rounded-2xl max-md:border max-md:p-1 max-md:shadow-[var(--shadow-dialog)]",
                  // Rows keep their height in a menu taller than the screen, which scrolls.
                  "max-md:[&>*]:shrink-0",
                  PHONE_MENU_ROWS,
                  !secondaryOpen && "max-md:hidden",
                )}
              >
                {secondaryActions}
                {/* Mounted only while open: unlike a secondary action, a menu
                    entry owns no dialog that closing the menu would unmount. */}
                {secondaryOpen && menuEntries.length > 0 && (
                  <>
                    {secondaryActions && (
                      <div role="separator" className="bg-border mx-1 my-1 h-px md:hidden" />
                    )}
                    <PageMenuRows entries={menuEntries} onDone={() => setSecondaryOpen(false)} />
                  </>
                )}
              </div>
              {menuEntries.length > 0 && (
                <PageMenuDropdown
                  entries={menuEntries}
                  triggerRef={menuTriggerRef}
                  tour={menuTour}
                />
              )}
            </>
          )}
          {actions}
        </div>
      </div>
    </div>
  );
}

/** The access mark: an icon in a ring, its label read out and shown on hover. */
function AccessMark({ access, className }: { access: PageAccess; className?: string }) {
  const Icon = access.icon;
  return (
    <span
      role="img"
      aria-label={access.label}
      title={access.label}
      className={cn(
        "bg-background text-muted-foreground border-border inline-flex size-5 shrink-0 items-center justify-center rounded-full border",
        className,
      )}
    >
      <Icon className="size-3" aria-hidden />
    </span>
  );
}
