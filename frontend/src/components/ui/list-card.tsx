"use client";

import { Search, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";
import type { HTMLAttributes, ReactNode } from "react";

import { EmptyIllustration } from "@/components/illustrations/empty-illustration";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/**
 * `fill` stretches a list to the page's height from a tablet up, where it scrolls
 * inside its card and keeps its header and pager in view. On a phone the list is
 * as tall as its rows and the page scrolls: one scroll per screen, as iOS and
 * Android draw it, instead of a short box scrolling inside a page.
 */
const FILL = "flex flex-col md:min-h-0 md:flex-1";

/** Table lists keep a shared frame; galleries place their cards directly on the page. */
export function ListCard({
  title,
  counted,
  controls,
  action,
  namedByPage = false,
  layout = "panel",
  fill = false,
  className,
  empty = false,
  contentClassName,
  headerTour,
  children,
  ...rest
}: {
  ref?: import("react").Ref<HTMLDivElement>;
  title: string;
  /**
   * The count line, already formatted through the caller's ICU plural
   * ("40 skills", "1 key stored") - the noun declines with the number, so no
   * parameter can carry it (#362). `null` while the request is in flight
   * draws a skeleton. Omit when the table needs no count line. Rendering "0 skills" before the answer would state
   * something about the organization nothing has said yet.
   */
  counted?: string | null;
  /** The header's right side - a search box, a view toggle. */
  controls?: ReactNode;
  /**
   * The list's primary action - Invite member, New group, Create key - at the
   * header's right end, the one place every list page keeps it. An `empty` list
   * drops it with the rest of the toolbar; its empty state offers the action.
   */
  action?: ReactNode;
  /**
   * The card is the page's own list, under a page header that already names
   * it. "Skills" over "Skills · 11 skills" said the same word twice before the
   * first row, so the header becomes a toolbar - the count, then the controls -
   * and the title is kept for a screen reader only.
   */
  namedByPage?: boolean;
  /** Grid content has gallery padding; flush tables can set contentClassName. */
  layout?: "panel" | "grid";
  /** Fill the remaining page area, including an empty list. */
  fill?: boolean;
  /**
   * Under `namedByPage`: there is nothing yet, so there is nothing to count or
   * search, and a strip reading "0 skills" above "No skills yet" said it twice.
   * The toolbar is dropped and the empty state stands alone.
   */
  empty?: boolean;
  contentClassName?: string;
  /**
   * A walkthrough anchor (`data-tour`) on the header alone. A stop that describes
   * the card spotlights this rather than the card, whose body is the whole list —
   * lighting a catalog taller than the screen highlights nothing.
   */
  headerTour?: string;
  children: ReactNode;
} & HTMLAttributes<HTMLDivElement>) {
  if (namedByPage) {
    const gallery = layout === "grid";
    const Frame = gallery ? "div" : Card;
    return (
      <Frame data-list-layout={layout} className={cn("min-w-0", fill && FILL, className)} {...rest}>
        <CardHeader
          hidden={empty || (counted === undefined && !controls && !action)}
          data-tour={headerTour}
          className={cn(
            "shrink-0 flex-col gap-3 space-y-0 py-3 sm:min-h-14 sm:flex-row sm:items-center sm:justify-between",
            gallery ? "px-0" : "border-b px-4 sm:px-5",
          )}
        >
          <CardTitle className="sr-only">{title}</CardTitle>
          {controls && (
            <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2 max-sm:[&>div:only-child]:flex-1">
              {controls}
            </div>
          )}
          {counted !== undefined && (
            <div className="text-muted-foreground shrink-0 text-xs tabular-nums sm:ml-auto">
              {counted === null ? <Skeleton className="h-4 w-24" /> : counted}
            </div>
          )}
          {action && (
            <div
              data-slot="list-action"
              className={cn(
                "flex shrink-0 flex-wrap items-center gap-2",
                counted === undefined && "sm:ml-auto",
              )}
            >
              {action}
            </div>
          )}
        </CardHeader>
        <CardContent
          data-list-layout={layout}
          className={cn(
            "list-card-content",
            layout === "grid" ? cn("p-0 pt-2", contentClassName) : contentPadding(contentClassName),
            fill && FILL,
          )}
        >
          {children}
        </CardContent>
      </Frame>
    );
  }
  return (
    <Card className={cn(fill && FILL, className)} {...rest}>
      {/* A column on a phone: beside a search box and three filters the title
          was squeezed to "Catalo", and it is the one thing in the header that
          says what the card is. */}
      <CardHeader
        data-tour={headerTour}
        className="shrink-0 flex-col gap-3 space-y-0 border-b px-4 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-5"
      >
        <div className="shrink-0 space-y-1">
          <CardTitle className="console-section-title leading-6">{title}</CardTitle>
          <CardDescription className="text-xs">
            {counted === null ? <Skeleton className="h-3 w-24" /> : counted}
          </CardDescription>
        </div>
        {(controls || action) && (
          <div className="flex min-w-0 flex-wrap items-center gap-2 max-sm:w-full max-sm:[&>div:only-child]:flex-1">
            {controls}
            {action && (
              <div data-slot="list-action" className="flex shrink-0 flex-wrap items-center gap-2">
                {action}
              </div>
            )}
          </div>
        )}
      </CardHeader>
      <CardContent
        data-list-layout={layout}
        className={cn(
          "list-card-content",
          layout === "grid" ? cn("p-4 sm:p-5", contentClassName) : contentPadding(contentClassName),
          fill && FILL,
        )}
      >
        {children}
      </CardContent>
    </Card>
  );
}

/**
 * The content's classes: tighter on a phone, where a card of cards spent a third
 * of the width on two paddings - unless the caller sets padding of its own.
 *
 * Not `cn("p-3 sm:p-5", own)`: merging drops `p-3` for the caller's `p-0` but
 * keeps `sm:p-5`, so a flush table regained a 20px inset from the small
 * breakpoint up.
 */
function contentPadding(own: string | undefined): string {
  // A caller that sets padding of its own keeps the plain default under it -
  // "pb-6" still wants the other three sides - and merges cleanly with it.
  return own !== undefined && /(^|\s)p[xytrbl]?-/.test(own)
    ? cn("p-5", own)
    : cn("p-3 sm:p-5", own);
}

/**
 * The filter strip at the top of a `ListCard`'s flush (`p-0`) content -
 * selects, facet pills, canned views, whatever narrows the table below it.
 *
 * Inside the card on purpose: a control that narrows a table belongs in the
 * container the table lives in, and half the pages had grown their own row
 * floating above the card - each with its own gap, its own alignment, and no
 * divider. One strip, one set of classes.
 */
export function ListCardControlsRow({
  className,
  children,
  ...props
}: {
  className?: string;
  children: ReactNode;
} & HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        // Wrapped on every screen: swiped sideways on a phone, the last
        // filter sat past the edge cut mid-word, and nobody found it.
        "border-border flex shrink-0 flex-wrap items-center gap-2 border-b px-4 py-3 sm:px-5",
        className,
      )}
      {...props}
    >
      {children}
    </div>
  );
}

/**
 * The foot strip of a `ListCard`'s flush content - a pager, a load-more, a
 * "showing X of Y" line. The counterpart of `ListCardControlsRow`.
 */
export function ListCardFootRow({
  className,
  children,
}: {
  className?: string;
  children: ReactNode;
}) {
  return (
    <div
      className={cn(
        "border-border bg-card sticky bottom-0 z-20 mt-auto shrink-0 rounded-b-xl border-t px-4 py-3 sm:px-5",
        className,
      )}
    >
      {children}
    </div>
  );
}

/**
 * The empty state for content *inside* a `ListCard`.
 *
 * Not `EmptyState`: that component draws its own bordered box, and inside a
 * card it would frame one message twice - the reason four pages each carried
 * this block inline before it was shared.
 */
export function ListCardEmpty({
  icon: Icon,
  onClearFilters,
  title,
  description,
  cta,
  alternative,
  className,
}: {
  icon: LucideIcon;
  className?: string;
  /** Filtered absence shares a search icon and a clear action across catalogs. */
  onClearFilters?: () => void;
  title: string;
  description?: ReactNode;
  cta?: { label: ReactNode; onClick: () => void };
  /** Another way to the first item, beside `cta`: a template, say, rather than a blank one. */
  alternative?: { label: ReactNode; onClick: () => void };
}) {
  const t = useTranslations("ui");
  const action = onClearFilters ? { label: t("clearFilters"), onClick: onClearFilters } : cta;
  return (
    <div
      className={cn(
        "flex min-h-56 shrink-0 flex-col items-center justify-center px-5 py-8 text-center",
        !onClearFilters && "flex-1",
        className,
      )}
    >
      <EmptyIllustration icon={onClearFilters ? Search : Icon} />
      <p className="text-foreground mt-4 text-base font-semibold tracking-tight">{title}</p>
      {description && (
        <p className="text-muted-foreground mx-auto mt-1.5 max-w-sm text-sm leading-relaxed">
          {description}
        </p>
      )}
      {action && (
        <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
          <Button variant="outline" size="sm" onClick={action.onClick}>
            {action.label}
          </Button>
          {!onClearFilters && alternative && (
            <Button variant="ghost" size="sm" onClick={alternative.onClick}>
              {alternative.label}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
