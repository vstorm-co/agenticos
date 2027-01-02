"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";

import { Card } from "@/components/ui";
import type { WidgetOptions } from "@/lib/dashboard/layouts";
import { CARD_SURFACE } from "@/lib/dashboard/system";
import { heldFigures } from "@/lib/query-freshness";
import { cn } from "@/lib/utils";
import { useCardContext } from "./card-context";
import { WidgetOptionSuffix } from "./widget-option-suffix";

interface WidgetFrameProps {
  title: string;
  /** What the title counts by, in muted text beside it: "by runs", "8 of 11 active". */
  suffix?: ReactNode;
  /** The period, agent or person this card alone is narrowed to. */
  options?: WidgetOptions;
  /** A link to the page holding the rest. */
  seeAll?: string;
  seeAllLabel?: string;
  /** Previews that are cards themselves stand on the page, with no card around them. */
  bare?: boolean;
  /** The body names itself - figures as tabs - so the title is for a screen reader. */
  untitled?: boolean;
  /** The body still draws the last period's answer while the next one loads. */
  isStale?: boolean;
  className?: string;
  children: ReactNode;
}

/** The one card every widget is drawn in: a title row, a link, and a body as tall as it needs. */
export function WidgetFrame({
  title,
  suffix,
  options,
  seeAll,
  seeAllLabel,
  bare = false,
  untitled = false,
  isStale = false,
  className,
  children,
}: WidgetFrameProps) {
  const t = useTranslations("dashboard");
  const { controls } = useCardContext();
  const framed = !bare || controls !== undefined;
  // A narrowed card says what it is narrowed to, so its title row stays.
  const narrowed = Boolean(options?.agentId || options?.userId || options?.period);
  const headless = untitled && !narrowed;

  return (
    <Card
      data-bare={framed ? undefined : ""}
      className={cn(
        "group @container/widget relative flex h-full min-w-0 flex-col shadow-none",
        framed
          ? cn(CARD_SURFACE, "rounded-2xl p-5 max-md:p-4")
          : "rounded-none border-0 bg-transparent pt-3",
        className,
      )}
    >
      <div
        className={cn(
          "mb-3 flex min-h-5 items-center justify-between gap-3",
          headless && "sr-only",
          controls !== undefined && "pe-14",
        )}
      >
        <div className="flex min-w-0 items-center gap-2">
          <h3 title={title} className="truncate text-sm leading-5 font-semibold tracking-tight">
            {title}
          </h3>
          {suffix ? <span className="text-muted-foreground shrink-0 text-xs">{suffix}</span> : null}
          <WidgetOptionSuffix options={options} />
        </div>
        {seeAll && controls === undefined ? (
          <Link
            href={seeAll}
            className="text-muted-foreground hover:text-foreground touch-hit relative shrink-0 rounded-md text-xs"
          >
            {seeAllLabel ?? t("seeAll")}
          </Link>
        ) : null}
      </div>
      {controls === undefined ? null : (
        <div className="absolute end-3 top-3 z-10 flex items-center">{controls}</div>
      )}
      <div inert={controls !== undefined} {...heldFigures(isStale, "flex min-h-0 flex-1 flex-col")}>
        {children}
      </div>
    </Card>
  );
}
