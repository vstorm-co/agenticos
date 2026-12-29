"use client";

import Link from "next/link";
import { Plus } from "lucide-react";
import type { ReactNode } from "react";

import type { WidgetId } from "@/lib/dashboard/registry";
import { cn } from "@/lib/utils";
import { useCardContext } from "../card-context";
import { useNextStep } from "../widget-states";
import { WidgetOutline } from "../widget-outline";

export interface CardRow {
  id: string;
  /** A 32px face, logo or glyph. */
  mark?: ReactNode;
  title: ReactNode;
  sub?: ReactNode;
  /** A value or a button at the row's end. */
  end?: ReactNode;
  href?: string;
  /** Under the lines, where the row needs somebody and a button beside them would cut the reason. */
  action?: ReactNode;
  /** What the link is called when the title is not plain text. */
  label?: string;
}

/**
 * The list every card draws: a mark, a title over a quiet line, a value.
 *
 * With only a row or two it says what comes next - `next` names the widget
 * whose step to offer - and the rest of the card fades out in outline, so a
 * first day keeps the shape of a busy one. A list where few is good news passes
 * no `next` and ends where its rows do.
 */
export function CardRows({
  rows,
  next,
  fill = 4,
  divided = false,
}: {
  rows: CardRow[];
  next?: WidgetId;
  fill?: number;
  divided?: boolean;
}) {
  return (
    <>
      <ul className={cn(divided && "divide-border divide-y")}>
        {rows.map((row) => (
          <li
            key={row.id}
            className={cn(
              "relative flex min-h-14 items-center gap-3 py-1.5",
              divided && "min-h-16 py-3 first:pt-1",
            )}
          >
            {row.mark ? (
              <span
                className={cn(
                  "flex size-8 shrink-0 items-center justify-center",
                  row.action && "self-start",
                )}
                aria-hidden
              >
                {row.mark}
              </span>
            ) : null}
            <span className="min-w-0 flex-1">
              {row.href ? (
                <Link
                  href={row.href}
                  aria-label={row.label}
                  className="hover:before:bg-foreground/[0.04] block truncate text-sm font-medium outline-none before:absolute before:-inset-x-2 before:inset-y-0 before:rounded-xl before:transition-colors focus-visible:before:ring-2"
                >
                  {row.title}
                </Link>
              ) : (
                <span className="block truncate text-sm font-medium">{row.title}</span>
              )}
              {row.sub ? (
                <span
                  className={cn(
                    "text-muted-foreground block text-xs",
                    row.action ? "mt-0.5 text-pretty" : "truncate",
                  )}
                >
                  {row.sub}
                </span>
              ) : null}
              {row.action ? <span className="relative mt-2 block">{row.action}</span> : null}
            </span>
            {row.end !== undefined && row.end !== null ? (
              <span className="relative shrink-0 text-sm tabular-nums">{row.end}</span>
            ) : null}
          </li>
        ))}
      </ul>
      {next ? <RestOfCard widget={next} taken={rows.length} fill={fill} /> : null}
    </>
  );
}

/** Below too few rows: the next step, then the outline of the rows to come. */
export function RestOfCard({
  widget,
  taken,
  fill = 4,
  shape = "list",
}: {
  widget: WidgetId;
  taken: number;
  fill?: number;
  shape?: "list" | "rank";
}) {
  const { still } = useCardContext();
  const step = useNextStep(widget);
  if (taken >= fill) return null;
  const left = fill - taken - (step ? 1 : 0);
  return (
    <>
      {step ? (
        <Link
          href={step.href}
          className={cn(
            "text-muted-foreground hover:text-foreground flex items-center gap-3 rounded-xl text-sm transition-colors",
            shape === "rank" ? "min-h-[3.25rem]" : "min-h-14",
          )}
        >
          <span
            className={cn(
              "grid shrink-0 place-items-center rounded-full border border-dashed",
              shape === "rank" ? "size-7" : "size-8",
            )}
            aria-hidden
          >
            <Plus className="size-4" />
          </span>
          {step.label}
        </Link>
      ) : null}
      {left > 0 ? (
        <WidgetOutline
          shape={shape}
          rows={left}
          from={1}
          className={cn(!still && "animate-in fade-in duration-500 motion-reduce:animate-none")}
        />
      ) : null}
    </>
  );
}
