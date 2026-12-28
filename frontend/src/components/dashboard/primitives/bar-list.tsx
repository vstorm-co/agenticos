"use client";

import { forwardRef, type HTMLAttributes, type ReactNode } from "react";
import Link from "next/link";
import { useLocale } from "next-intl";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui";
import { MARK_CLASS, TRACK_CLASS } from "@/lib/dashboard/system";
import { cn } from "@/lib/utils";

export interface BarListItem {
  label: string;
  value: number;
  /** What to print beside the track; defaults to the value itself. */
  display?: string;
  /**
   * The row's own mark - an agent's avatar, a surface's brand glyph. Decorative:
   * the label beside it carries the name, so a mark is never the only thing
   * saying which row this is. The same faces the run table draws, from the same
   * modules, so one agent does not wear two.
   */
  icon?: ReactNode;
  /**
   * Where this row's own rows live - Activity, narrowed to what the row names.
   * A card that says "Mattermost 31" and cannot offer those 31 is a dead end,
   * which is what every slice on this page was until #768 put the run history's
   * filters in the URL. Absent on a row with nothing to point at.
   */
  href?: string;
  /** Makes the row a toggle button instead of a link: a filter the row switches on and off. */
  onSelect?: () => void;
  /** Whether that filter is on. */
  pressed?: boolean;
  /** More than the label says, for the hover: what a folded row holds. */
  detail?: string;
}

/**
 * Rows keep their intrinsic height; WidgetFrame scrolls lists that exceed the cell.
 *
 * Label / proportional track / value rows. Plain divs, no chart library:
 * the values are printed as text by design, so colour is never the only
 * channel and a screen reader gets the same numbers a sighted reader does.
 *
 * Every bar is one hue. These are nominal categories - surfaces, models,
 * agents - and colouring each differently would spend the identity channel
 * re-encoding what bar length already says.
 *
 * The label and value share a row, with the track underneath. Long model
 * names then keep the same room as agent names, even in a narrow card.
 *
 * The hover is where a truncated label goes. A model id or a provider-prefixed
 * name outruns the label column on the narrowest card this list appears in, and
 * a native `title` is not reachable from a keyboard.
 */
export function BarList({
  items,
  className,
  markClassName = MARK_CLASS,
}: {
  items: BarListItem[];
  className?: string;
  /** The filled part's colour, for a list whose bars carry a fixed meaning. */
  markClassName?: string;
}) {
  const locale = useLocale();
  const max = Math.max(...items.map((item) => item.value), 1);
  return (
    <div className={cn("flex shrink-0 flex-col gap-1", className)}>
      {items.map((item) => (
        <Tooltip key={item.label}>
          <TooltipTrigger asChild>
            {/* The row is the hit target, not the thin bar inside it: with
                `py-2` it clears the 24px a pointer can actually land on.
                A row with somewhere to go is a link - focusable, because it now
                does something when activated; one without stays a plain div, so
                a tab stop is never a promise of interactivity a row cannot
                keep. Nothing is gated behind the hover: the truncation is CSS,
                so the full label is in the DOM and a screen reader reads it
                whole. */}
            <Row
              href={item.href}
              label={item.label}
              onSelect={item.onSelect}
              pressed={item.pressed}
            >
              <span className="text-foreground flex min-w-0 items-center gap-2 font-medium">
                {/* 20px, the size the run table draws an agent at. A mark here
                    is sometimes a glyph and sometimes initials, and initials
                    need the room: two of them never fitted the 16px circle this
                    was, whatever type scale the widget asked for - see
                    `ui/avatar.tsx` on why asking had no effect. */}
                {item.icon ? (
                  <span className="flex size-5 shrink-0 items-center justify-center" aria-hidden>
                    {item.icon}
                  </span>
                ) : null}
                <span className="min-w-0 truncate">{item.label}</span>
              </span>
              <span
                className={cn("order-3 col-span-2 h-1.5 overflow-hidden rounded-full", TRACK_CLASS)}
              >
                <span
                  className={cn("block h-full rounded-full", markClassName)}
                  style={{ width: `${(item.value / max) * 100}%` }}
                />
              </span>
              <span className="text-muted-foreground shrink-0 text-right tabular-nums">
                {item.display ?? item.value.toLocaleString(locale)}
              </span>
            </Row>
          </TooltipTrigger>
          <TooltipContent side="top" className="flex items-center gap-2">
            <span>{item.label}</span>
            <span className="font-medium">{item.display ?? item.value.toLocaleString(locale)}</span>
            {item.detail && <span className="text-muted-foreground">{item.detail}</span>}
          </TooltipContent>
        </Tooltip>
      ))}
    </div>
  );
}

/**
 * The row itself: a toggle when it filters, a link when it has somewhere to go, a
 * plain box otherwise. What the tooltip trigger hands it - its pointer and focus
 * handlers, its state - goes onto that element, or the hover never opens.
 *
 * `forwardRef` because Radix's `asChild` hands the tooltip trigger's ref to
 * whatever this returns, and a function component that swallows it leaves the
 * tooltip anchored to nothing.
 */
const Row = forwardRef<
  HTMLElement,
  Omit<HTMLAttributes<HTMLElement>, "onSelect"> & {
    href?: string;
    label: string;
    onSelect?: () => void;
    pressed?: boolean;
    children: ReactNode;
  }
>(function Row({ href, label, onSelect, pressed, children, onClick, ...trigger }, ref) {
  const className = cn(
    "grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2 rounded-lg px-1 py-2 text-xs transition-colors",
    href || onSelect
      ? "hover:bg-muted/60 focus-visible:ring-ring outline-none focus-visible:ring-2"
      : "cursor-default",
    onSelect && "w-full border border-transparent text-left",
    pressed && "border-[var(--series-1)]/40 bg-[var(--series-1)]/10 hover:bg-[var(--series-1)]/15",
  );
  if (onSelect) {
    return (
      <button
        {...trigger}
        ref={ref as React.Ref<HTMLButtonElement>}
        type="button"
        aria-pressed={pressed === true}
        className={className}
        onClick={(event) => {
          onClick?.(event);
          onSelect();
        }}
      >
        {children}
      </button>
    );
  }
  if (!href) {
    return (
      <div
        {...trigger}
        onClick={onClick}
        ref={ref as React.Ref<HTMLDivElement>}
        className={className}
      >
        {children}
      </div>
    );
  }
  return (
    <Link
      {...trigger}
      onClick={onClick}
      ref={ref as React.Ref<HTMLAnchorElement>}
      href={href}
      aria-label={label}
      className={className}
    >
      {children}
    </Link>
  );
});
