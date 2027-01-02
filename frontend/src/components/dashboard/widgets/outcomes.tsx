"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";

import { statusTally } from "@/lib/run-outcomes";
import { cardRunsHref, type RunFilters } from "@/lib/runs/filter-params";
import { SplitList } from "../primitives/split-list";
import { WidgetFrame } from "../widget-frame";
import type { DashboardWidgetProps } from "./types";
import { UsageBody } from "./usage-body";

/**
 * How the window's runs ended, as parts of one whole.
 *
 * Every row but the last opens the runs it counts. The last is several statuses
 * at once and the filter takes one, so it keeps its count and offers no link
 * rather than pointing at half of what it counted. A part with nothing in it is
 * left out, except the two everybody looks for.
 */
export function OutcomesWidget({ title, period, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.outcomes");

  return (
    <WidgetFrame title={title} seeAll={cardRunsHref({ period, card: options })} options={options}>
      <UsageBody widget="outcomes" period={period} options={options}>
        {(usage) => {
          const byStatus = usage.by_status ?? [];
          const of = (status: string) => byStatus.find((row) => row.status === status)?.runs ?? 0;
          const tally = statusTally(byStatus, usage.partial_runs);
          const parts: {
            id: string;
            value: number;
            color: string;
            status?: RunFilters["status"];
          }[] = [
            // A clean completion is a `completed` run with no partial reason, so
            // the link lists those and not the partial answers counted apart.
            {
              id: "completed",
              value: tally.completed,
              color: "var(--color-success)",
              status: "whole",
            },
            {
              id: "failed",
              value: of("failed"),
              color: "var(--color-destructive)",
              status: "failed",
            },
            {
              id: "partial",
              value: of("completed") - tally.completed,
              color: "var(--color-warning)",
              status: "partial",
            },
            {
              id: "budget_exceeded",
              value: of("budget_exceeded"),
              color: "var(--color-destructive)",
              status: "budget_exceeded",
            },
            {
              id: "awaiting_approval",
              value: of("awaiting_approval"),
              color: "var(--color-warning)",
              status: "awaiting_approval",
            },
            {
              id: "other",
              value: of("running") + of("cancelled") + of("guardrail_blocked") + of("loop_stopped"),
              color: "oklch(from var(--color-foreground) l c h / 0.25)",
            },
          ];
          const shown = parts.filter(
            (part) => part.value > 0 || part.id === "completed" || part.id === "failed",
          );
          return (
            <SplitList
              parts={shown.map((part) => ({
                id: part.id,
                value: part.value,
                color: part.color,
                label:
                  part.status && part.value > 0 ? (
                    <Link
                      href={cardRunsHref({
                        period,
                        card: options,
                        filters: { status: part.status },
                      })}
                      className="hover:underline"
                    >
                      {t(`status.${part.id}`)}
                    </Link>
                  ) : (
                    t(`status.${part.id}`)
                  ),
              }))}
            />
          );
        }}
      </UsageBody>
    </WidgetFrame>
  );
}
