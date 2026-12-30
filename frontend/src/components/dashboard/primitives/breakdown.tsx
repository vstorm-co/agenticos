"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { seriesColor } from "@/lib/dashboard/system";
import type { WidgetId } from "@/lib/dashboard/registry";
import { BarList, type BarListItem } from "./bar-list";
import { SplitList } from "./split-list";

export interface BreakdownRow extends BarListItem {
  icon?: ReactNode;
}

/**
 * One set of named quantities, drawn either way a reader might want it.
 *
 * **Bars** rank ("which surface is busiest, and by how much"); one bar cut into
 * blocks shows **composition** ("what share of everything came from Slack"). Only
 * the second spends the categorical ramp: there position says nothing.
 */
export function Breakdown({
  rows,
  style,
  next,
}: {
  rows: BreakdownRow[];
  /** `donut` is what stored layouts call the one bar, from when it was a ring. */
  style: "bars" | "donut";
  /** The widget whose short ranking to finish in outline. */
  next?: WidgetId;
}) {
  if (style === "bars") return <BarList items={rows} next={next} />;
  return (
    <SplitList
      parts={rows.map((row, index) => ({
        id: row.label,
        label: row.href ? (
          <Link href={row.href} className="hover:underline">
            {row.label}
          </Link>
        ) : (
          row.label
        ),
        value: row.value,
        color: seriesColor(index),
      }))}
    />
  );
}
