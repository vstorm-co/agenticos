"use client";

import { useLocale } from "next-intl";
import Link from "next/link";
import type { ReactNode } from "react";

import { MARK_CLASS, TRACK_CLASS } from "@/lib/dashboard/system";
import type { WidgetId } from "@/lib/dashboard/registry";
import { cn } from "@/lib/utils";
import { RestOfCard } from "./card-rows";

export interface BarListItem {
  label: string;
  value: number;
  /** What to print, when a plain number is not it. */
  display?: string;
  icon?: ReactNode;
  href?: string;
}

/**
 * A ranking, one line a row: who, how much against the first, the figure.
 *
 * The bar is drawn against the longest one rather than the total, so the first
 * row is always full and the gaps below it read.
 */
export function BarList({
  items,
  next,
  fill = 4,
  className,
}: {
  items: BarListItem[];
  /** The widget whose next step to offer when the ranking is short. */
  next?: WidgetId;
  fill?: number;
  className?: string;
}) {
  const locale = useLocale();
  const max = Math.max(...items.map((item) => item.value), 1);
  return (
    <div className={className}>
      <ul>
        {items.map((item, index) => (
          <li
            key={`${item.label}-${index}`}
            className="relative flex min-h-[3.25rem] items-center gap-3 text-sm"
          >
            {item.icon ? (
              <span className="flex size-7 shrink-0 items-center justify-center" aria-hidden>
                {item.icon}
              </span>
            ) : null}
            {item.href ? (
              <Link
                href={item.href}
                title={item.label}
                className="hover:before:bg-foreground/[0.04] min-w-0 flex-1 truncate font-medium outline-none before:absolute before:-inset-x-2 before:inset-y-0 before:rounded-xl before:transition-colors focus-visible:before:ring-2"
              >
                {item.label}
              </Link>
            ) : (
              <span title={item.label} className="min-w-0 flex-1 truncate font-medium">
                {item.label}
              </span>
            )}
            <span
              aria-hidden
              className={cn("h-1.5 w-20 shrink-0 overflow-hidden rounded-full", TRACK_CLASS)}
            >
              <span
                className={cn("block h-full rounded-full", MARK_CLASS)}
                style={{ width: `${(item.value / max) * 100}%` }}
              />
            </span>
            <span className="min-w-10 shrink-0 text-right tabular-nums">
              {item.display ?? item.value.toLocaleString(locale)}
            </span>
          </li>
        ))}
      </ul>
      {next ? <RestOfCard widget={next} taken={items.length} fill={fill} shape="rank" /> : null}
    </div>
  );
}
