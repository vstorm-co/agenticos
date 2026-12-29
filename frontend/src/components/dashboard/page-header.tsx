"use client";

import Link from "next/link";
import { createPortal } from "react-dom";
import { ChevronLeft, ChevronRight, MoreHorizontal, type LucideIcon } from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState, type ReactNode, type Ref } from "react";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { PhoneResourceIcon } from "@/components/ui/phone-resource-row";
import { PhoneSheetGrip } from "@/components/ui/phone-sheet-grip";
import { Button } from "@/components/ui/button";
import { offerPageToolbar } from "@/components/ui/page-toolbar-slot";

import { PageMenuDropdown, PageMenuRows, presentEntries, type PageMenuEntries } from "./page-menu";

import { PageHelp } from "@/components/onboarding/page-help";
import { cn } from "@/lib/utils";
import { useTranslations } from "next-intl";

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
  /** The matching list avatar on pages whose desktop heading is text only. */
  phoneIcon?: ReactNode;
  /** An editor may need to confirm a discard before leaving. */
  onPhoneBack?: () => void;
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
  icon: desktopIcon,
  phoneIcon,
  onPhoneBack,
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
  const phone = usePhoneLayout();
  const icon =
    phone && phoneIcon ? <PhoneResourceIcon>{phoneIcon}</PhoneResourceIcon> : desktopIcon;
  const back = breadcrumbs
    ?.slice(0, -1)
    .reverse()
    .find((crumb) => crumb.href);
  const [backSlot, setBackSlot] = useState<HTMLElement | null>(null);
  const attachBackLink = useCallback((element: HTMLDivElement | null) => {
    if (element) setBackSlot(element.ownerDocument.getElementById("mobile-back-slot"));
  }, []);
  const menuEntries = presentEntries(menu);
  const helpAfterSummary = Boolean(description) && descriptionMode === "summary";
  const folded = Boolean(secondaryActions) || menuEntries.length > 0;
  const t = useTranslations("dashboard");
  const [summaryOpen, setSummaryOpen] = useState(false);
  const backContent = (
    <>
      <ChevronLeft className="size-5 shrink-0 rtl:rotate-180" aria-hidden />
      <span className="truncate">{back?.label}</span>
    </>
  );
  const backClass =
    "inline-flex h-11 max-w-[42vw] items-center gap-1 rounded-xl pe-2 text-sm font-medium";
  return (
    <div
      ref={back?.href ? attachBackLink : undefined}
      data-detail-heading={back?.href ? "" : undefined}
      className={cn("shrink-0", className)}
    >
      {back?.href &&
        backSlot &&
        createPortal(
          onPhoneBack ? (
            <button type="button" className={backClass} data-phone-back onClick={onPhoneBack}>
              {backContent}
            </button>
          ) : (
            <Link href={back.href} className={backClass}>
              {backContent}
            </Link>
          ),
          backSlot,
        )}
      {breadcrumbs && breadcrumbs.length > 0 && (
        <nav
          aria-label={t("breadcrumb")}
          className={cn("mb-1 sm:mb-2", back?.href && backSlot && "max-md:hidden")}
        >
          <ol className="text-muted-foreground flex flex-wrap items-center gap-2 text-xs">
            {breadcrumbs.map((c, i) => {
              const last = i === breadcrumbs.length - 1;
              return (
                <li key={`${c.label}-${i}`} className="flex items-center gap-2">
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
      <div
        data-page-heading
        className="flex flex-wrap items-start justify-between gap-x-3 gap-y-2 sm:gap-x-6 sm:gap-y-3"
      >
        <div className="min-w-0 flex-1 basis-auto">
          {/* The name, its help and the facts about it (a status, a record
              count) share one line, wrapping only when the width runs out:
              stacked, they and a summary took three rows above the content. */}
          <div className="flex min-h-9 flex-wrap items-center gap-x-2 gap-y-2.5 sm:gap-x-3 sm:gap-y-1">
            <div data-page-name className="flex min-w-0 items-center gap-2 sm:gap-3">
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
              {!phone && !helpAfterSummary && (
                <PageHelp description={descriptionMode === "help" ? (description ?? help) : help} />
              )}
            </div>
            {badges && (
              <div
                role="group"
                aria-label={t("pageStatus")}
                className="flex min-w-0 flex-wrap items-center gap-2 whitespace-nowrap max-md:whitespace-normal"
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
          <div
            data-page-summary
            className="order-2 -mt-1 flex basis-full items-center gap-2 sm:-mt-2"
          >
            <p
              className={cn(
                "text-muted-foreground min-w-0 text-sm leading-5",
                !summaryOpen && "line-clamp-1 cursor-pointer",
              )}
              title={summaryOpen || typeof description !== "string" ? undefined : description}
              onClick={() => setSummaryOpen(true)}
            >
              {description}
            </p>
            {!phone && <PageHelp description={help} />}
          </div>
        )}
        {/* Wrapped on a phone: scrolled sideways, the Builder's last actions
            sat past the screen's edge with nothing saying they were there. */}
        <div
          className={cn(
            "page-actions relative order-1 flex w-auto max-w-full min-w-0 flex-wrap items-center gap-2 md:justify-end",
          )}
        >
          {!phone && (
            <div
              ref={offerPageToolbar}
              data-page-toolbar
              className="flex min-w-0 flex-wrap items-center justify-end gap-2 empty:hidden"
            />
          )}
          {folded &&
            (phone ? (
              <PhonePageActions entries={menuEntries}>{secondaryActions}</PhonePageActions>
            ) : (
              <>
                {secondaryActions}
                {menuEntries.length > 0 && (
                  <PageMenuDropdown
                    entries={menuEntries}
                    triggerRef={menuTriggerRef}
                    tour={menuTour}
                  />
                )}
              </>
            ))}
          {actions}
        </div>
      </div>
    </div>
  );
}

/** A child command can own a portalled form. Keep it mounted when closing
 * the sheet and release modal focus before the command opens its form. */
function PhonePageActions({
  children,
  entries,
}: {
  children: ReactNode;
  entries: ReturnType<typeof presentEntries>;
}) {
  const t = useTranslations("dashboard");
  const id = useId();
  const sheet = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (process.env.NODE_ENV === "production") return;
    if (sheet.current?.querySelector('[aria-haspopup="menu"]')) {
      // i18n-exempt: developer error for invalid composition, not interface copy
      console.error(
        "PageHeader: a menu inside secondaryActions nests on a phone; pass it as `menu`.",
      );
    }
  });
  const close = () => {
    sheet.current?.close();
    setOpen(false);
  };
  return (
    <>
      <Button
        type="button"
        variant="outline"
        size="icon"
        className="order-last size-11"
        aria-label={t("morePageActions")}
        aria-expanded={open}
        aria-haspopup="dialog"
        aria-controls={id}
        data-tour="page-secondary-actions"
        onClick={() => {
          sheet.current?.showModal();
          setOpen(true);
        }}
      >
        <MoreHorizontal aria-hidden />
      </Button>
      <dialog
        ref={sheet}
        id={id}
        data-phone-actions
        data-no-edge-swipe
        aria-label={t("morePageActions")}
        onClose={() => setOpen(false)}
        onClick={(event) => {
          if (event.target === event.currentTarget) close();
        }}
      >
        {open && <PhoneSheetGrip onDismiss={close} />}
        <div data-secondary-actions>
          <div
            className="contents"
            onClickCapture={(event) => {
              const target = event.target;
              if (
                target instanceof Element &&
                event.currentTarget.contains(target) &&
                target.closest("button:enabled, a[href]")
              )
                close();
            }}
          >
            {children}
          </div>
          {open && entries.length > 0 && (
            <>
              {children && <div role="separator" />}
              <PageMenuRows entries={entries} onDone={close} />
            </>
          )}
        </div>
      </dialog>
    </>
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
