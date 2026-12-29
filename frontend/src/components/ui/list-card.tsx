"use client";

import type { HTMLAttributes, ReactNode } from "react";
import { createPortal } from "react-dom";

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { usePageToolbarSlot } from "@/components/ui/page-toolbar-slot";
import { Skeleton } from "@/components/ui/skeleton";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { cn } from "@/lib/utils";

/**
 * `fill` stretches a list to the page's height from a tablet up, where it scrolls
 * inside its card and keeps its header and pager in view. On a phone the list
 * grows with its rows and the page scrolls: one scroll per screen, as iOS and
 * Android draw it, instead of a short box scrolling inside a page - and a short
 * list still reaches the bottom of the screen rather than ending halfway down.
 */
const FILL = "flex flex-col max-md:shrink-0 max-md:grow md:min-h-0 md:flex-1";

/**
 * A list with nothing in it yet says so in its empty state; a "0 skills" count
 * over it said it twice. A list filtered to nothing keeps its count.
 */
const NO_COUNT_WHEN_EMPTY = "[&:has([data-empty=none])_[data-slot=list-count]]:hidden";

export {
  ListCardEmpty,
  type ListCardEmptyAction,
  type ListCardEmptyProps,
} from "./list-card-empty";

/**
 * A page's own list (`namedByPage`) puts its count, search and filters on the
 * header's line (`usePageToolbarSlot`) and lies on the page under it, with no card
 * around it: the console's frame already bounds it, and a card inside that frame
 * drew a second border around the same content. A list that is one section among
 * others keeps its card, as on Overview and in settings.
 */
export function ListCard({
  title,
  counted,
  controls,
  action,
  namedByPage = false,
  framed = false,
  bare = false,
  layout = "panel",
  fill = false,
  className,
  empty = false,
  contentClassName,
  headerTour,
  children,
  ...rest
}: ListCardProps) {
  return namedByPage ? (
    <PageList
      {...{ title, counted, controls, action, layout, fill, empty, contentClassName, headerTour }}
      framed={framed}
      className={className}
      {...rest}
    >
      {children}
    </PageList>
  ) : (
    <SectionList
      {...{ title, counted, controls, action, bare, layout, fill, empty, contentClassName }}
      {...{ headerTour, className }}
      {...rest}
    >
      {children}
    </SectionList>
  );
}

type ListCardProps = {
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
   * drops it with the rest of the toolbar; its `ListCardEmpty` then carries the
   * action as `cta`, unless the page header already offers it.
   */
  action?: ReactNode;
  /**
   * The card is the page's own list, under a page header that already names
   * it. "Skills" over "Skills · 11 skills" said the same word twice before the
   * first row, so the header becomes a toolbar - the count, then the controls -
   * and the title is kept for a screen reader only.
   */
  namedByPage?: boolean;
  /**
   * With `namedByPage`: draws the card around the toolbar and the rows, for a tab
   * whose neighbours are framed tables, so switching tabs moves no control.
   */
  framed?: boolean;
  /**
   * A section of a larger surface, such as a record page's comments under its
   * fields: the same header and content with no frame of its own, so the page
   * stays one card instead of a stack of them.
   */
  bare?: boolean;
  /** Grid content has gallery padding; flush tables can set contentClassName. */
  layout?: "panel" | "grid";
  /** Fill the remaining page area, including an empty list. */
  fill?: boolean;
  /**
   * There is nothing yet, so there is nothing to count or search, and a strip
   * reading "0 skills" above "No skills yet" said it twice. The toolbar is
   * dropped and the empty state stands alone, under the title when the card has one.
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
} & HTMLAttributes<HTMLDivElement>;

type ListParts = Omit<ListCardProps, "namedByPage" | "framed">;

/** A page's own list: a toolbar over the rows, the title for a screen reader. */
function PageList({
  title,
  counted,
  controls,
  action,
  layout = "panel",
  fill = false,
  className,
  empty = false,
  contentClassName,
  headerTour,
  children,
  bare: _bare,
  framed = false,
  ...rest
}: ListParts & { framed?: boolean }) {
  // Beside the page's title from a tablet up; a phone keeps search under the title.
  const slot = usePageToolbarSlot();
  const phone = usePhoneLayout();
  const inHeader = slot !== null && !phone;
  {
    const gallery = layout === "grid";
    const Frame = framed ? Card : "div";
    return (
      <Frame
        data-list-layout={layout}
        data-list-frame={framed ? "card" : "page"}
        className={cn("min-w-0", fill && FILL, NO_COUNT_WHEN_EMPTY, className)}
        {...rest}
      >
        {inHeader ? (
          <CardTitle className="sr-only">{title}</CardTitle>
        ) : (
          <CardHeader
            data-list-toolbar
            hidden={empty || (counted === undefined && !controls && !action)}
            data-tour={headerTour}
            className={cn(
              // A column narrowed by an open side panel puts the count on a second line
              // rather than over the controls.
              // One control and one action share a line on a phone too.
              "shrink-0 flex-row flex-wrap items-center gap-3 space-y-0 py-3 sm:min-h-14 sm:justify-between",
              // Unframed, the filters start where the rows do, at the page's edge.
              framed ? "border-b px-(--card-pad)" : gallery ? "px-0" : "border-b px-0",
            )}
          >
            <CardTitle className="sr-only">{title}</CardTitle>
            {controls && (
              // A select beside the search box takes the box's height (#3959 review).
              <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2 sm:min-w-min md:[&_[role=combobox]]:h-(--field-height) max-sm:[&>div:only-child]:flex-1">
                {controls}
              </div>
            )}
            {counted !== undefined && (
              <div
                data-slot="list-count"
                className="text-muted-foreground shrink-0 text-xs tabular-nums sm:ml-auto"
              >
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
        )}
        {inHeader &&
          !empty &&
          createPortal(
            <div
              data-list-toolbar
              data-tour={headerTour}
              className="flex min-w-0 flex-wrap items-center justify-end gap-2 empty:hidden md:[&_[role=combobox]]:h-(--field-height)"
            >
              {counted !== undefined && (
                <div
                  data-slot="list-count"
                  className="text-muted-foreground mr-1 shrink-0 text-xs tabular-nums"
                >
                  {counted === null ? <Skeleton className="h-4 w-16" /> : counted}
                </div>
              )}
              {controls}
              {action && (
                <div data-slot="list-action" className="flex shrink-0 items-center gap-2">
                  {action}
                </div>
              )}
            </div>,
            slot,
          )}
        <CardContent
          data-list-layout={layout}
          className={cn(
            "list-card-content",
            layout === "grid"
              ? cn("p-0 pt-2", contentClassName)
              : framed
                ? contentPadding(contentClassName)
                : cn("px-0 py-3", contentClassName),
            fill && FILL,
          )}
        >
          {children}
        </CardContent>
      </Frame>
    );
  }
}

/** A list that is one section among others: its card, or none when `bare`. */
function SectionList({
  title,
  counted,
  controls,
  action,
  bare = false,
  layout = "panel",
  fill = false,
  className,
  empty = false,
  contentClassName,
  headerTour,
  children,
  ...rest
}: ListParts) {
  if (bare)
    return (
      <div className={cn("min-w-0", fill && FILL, className)} {...rest}>
        <div
          data-tour={headerTour}
          className="flex flex-wrap items-baseline gap-x-3 gap-y-2 px-(--card-pad) pt-6 pb-1"
        >
          <h2 className="console-section-title leading-6">{title}</h2>
          {counted !== undefined && (
            <span data-slot="list-count" className="text-muted-foreground text-xs tabular-nums">
              {counted === null ? <Skeleton className="h-3 w-16" /> : counted}
            </span>
          )}
          {(controls || action) && (
            <div className="ml-auto flex flex-wrap items-center gap-2">
              {controls}
              {action}
            </div>
          )}
        </div>
        <div data-list-layout={layout} className={cn("list-card-content", contentClassName)}>
          {children}
        </div>
      </div>
    );
  return (
    <Card className={cn(fill && FILL, NO_COUNT_WHEN_EMPTY, className)} {...rest}>
      {/* A column on a phone: beside a search box and three filters the title
          was squeezed to "Catalo", and it is the one thing in the header that
          says what the card is. */}
      <CardHeader
        data-tour={headerTour}
        className="shrink-0 flex-col gap-3 space-y-0 border-b px-(--card-pad) py-4 sm:flex-row sm:items-center sm:justify-between"
      >
        <div className="shrink-0 space-y-1">
          <CardTitle className="console-section-title leading-6">{title}</CardTitle>
          {!empty && counted !== undefined && (
            <CardDescription data-slot="list-count" className="text-xs">
              {counted === null ? <Skeleton className="h-3 w-24" /> : counted}
            </CardDescription>
          )}
        </div>
        {!empty && (controls || action) && (
          <div className="flex min-w-0 flex-wrap items-center gap-2 max-sm:w-full md:[&_[role=combobox]]:h-(--field-height) max-sm:[&>div:only-child]:flex-1">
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
          layout === "grid"
            ? cn("p-(--card-pad)", contentClassName)
            : contentPadding(contentClassName),
          fill && FILL,
        )}
      >
        {children}
      </CardContent>
    </Card>
  );
}

/** The content's classes: a card's padding, unless the caller sets its own. */
function contentPadding(own: string | undefined): string {
  return cn("p-(--card-pad)", own);
}

/**
 * One quiet line where the rows would be, for a card that is one of several on a
 * page: a full `ListCardEmpty` in each stacked three illustrations on one screen.
 * What starts the list is the header's `action`, where it stays once rows arrive.
 * Without children it is the line still loading, so the card does not change height.
 */
export function ListCardNote({ children }: { children?: ReactNode }) {
  return (
    <div className="text-muted-foreground px-(--card-pad) py-5 text-sm">
      {children ?? <Skeleton className="h-5 w-1/3" />}
    </div>
  );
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
        "border-border flex shrink-0 flex-wrap items-center gap-2 border-b px-(--card-pad) py-3",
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
        // Empty when its pager has one page to show and draws nothing.
        "border-border bg-card in-data-[list-frame=page]:bg-background sticky bottom-0 z-20 mt-auto shrink-0 rounded-b-xl border-t px-(--card-pad) py-3 empty:hidden in-data-[list-frame=page]:rounded-none",
        className,
      )}
    >
      {children}
    </div>
  );
}
