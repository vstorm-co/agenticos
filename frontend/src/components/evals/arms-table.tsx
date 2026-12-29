"use client";

import { DataTable } from "@/components/ui/data-table";
import { useMoney } from "@/components/providers/currency-provider";

import Link from "next/link";
import type { ReactNode } from "react";
import { CircleHelp, Coins, Gauge, Hash, ListChecks, Timer } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import { formatDateTime } from "@/lib/utils";
import type { ArmSummary, ComparisonSide, EvalRunArm } from "@/types/eval-runs";
import { percent, seconds } from "./format";
import { sideName, type SideCheck } from "./names";

function SideLabel({
  agentId,
  arm,
  baseline,
  check,
}: {
  agentId: string;
  arm: EvalRunArm;
  baseline: ComparisonSide | null;
  check: SideCheck | null | undefined;
}) {
  const t = useTranslations("evals");
  const locale = useLocale();
  const name = t("sideModel", { name: sideName(arm, t, check), model: arm.model_label });
  // A reused side answered nothing here: it is an earlier run's result, and
  // says which.
  if (arm.reused_from_arm_id === null || baseline === null) return <>{name}</>;
  return (
    <>
      {name}
      {" · "}
      <Link
        href={`${ROUTES.AGENTS}/${agentId}/evals/${baseline.run_id}`}
        className="text-muted-foreground underline underline-offset-4"
      >
        {baseline.finished_at
          ? t("arms.reusedFrom", { date: formatDateTime(baseline.finished_at, locale) })
          : t("arms.reused")}
      </Link>
    </>
  );
}

/** Two figures to a line where the table is stacked on a phone. */
const HALF = "@max-md/table:w-1/2";

/**
 * Every side of a run next to each other - the draft beside what is live, or
 * each model the candidate ran on - over every case, or over the cases
 * carrying `tag`. A run that measured itself against an earlier run without
 * keeping it as a side of its own still shows that run's numbers, from the
 * comparison.
 */
export function ArmsTable({
  agentId,
  arms,
  tag,
  live,
  baseline,
  check,
  baselineSummary,
}: {
  agentId: string;
  arms: EvalRunArm[];
  tag: string | null;
  /** Whether the run still answers, so an empty result is pending rather than undecided. */
  live: boolean;
  /** The side the candidate is compared with, to name the run a reused result came from. */
  baseline: ComparisonSide | null;
  /** What a check of a proposal measured, to name its candidate by what it adds. */
  check?: SideCheck | null;
  /** That side's numbers over the cases both answered, as the comparison read them. */
  baselineSummary: ArmSummary | null;
}) {
  const t = useTranslations("evals.arms");
  const tSide = useTranslations("evals");
  const locale = useLocale();
  const money = useMoney();
  const earlier =
    baseline !== null && baselineSummary !== null && !arms.some((arm) => arm.role === "baseline")
      ? baseline
      : null;
  const single = arms.length === 1 && earlier === null ? arms[0] : undefined;
  const summary =
    single?.failed_alike != null ? undefined : tag === null ? single?.summary : single?.by_tag[tag];
  const metrics = [
    { label: t("passRate"), value: percent(summary?.pass_rate ?? null, locale), icon: Gauge },
    {
      label: t("criteria"),
      value: percent(summary?.partial_credit ?? null, locale),
      icon: ListChecks,
    },
    {
      label: live ? t("pending") : t("undecided"),
      value: summary ? summary.incomplete + summary.ungraded : "—",
      icon: CircleHelp,
    },
    {
      label: t("costPerPass"),
      value: money.cost(summary?.cost_per_pass_usd ?? null, locale),
      icon: Coins,
    },
    {
      label: t("tokens"),
      value:
        summary?.avg_tokens == null
          ? "—"
          : new Intl.NumberFormat(locale).format(Math.round(summary.avg_tokens)),
      icon: Hash,
    },
    {
      label: t("latency"),
      value: t("p50p95", {
        p50: seconds(summary?.p50_ms ?? null, locale),
        p95: seconds(summary?.p95_ms ?? null, locale),
      }),
      icon: Timer,
    },
  ];
  if (single?.failed_alike != null) return null;
  if (single)
    return (
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3 space-y-0">
          <CardTitle>{tag === null ? t("singleTitle") : t("singleTitleTag", { tag })}</CardTitle>
          <p className="text-muted-foreground min-w-0 text-xs break-words">
            <SideLabel agentId={agentId} arm={single} baseline={baseline} check={check} />
          </p>
        </CardHeader>
        <CardContent className="border-t pt-4">
          <dl className="grid grid-cols-2 gap-3 xl:grid-cols-5">
            {metrics.map((metric) => (
              <div
                key={metric.label}
                className="bg-background/40 min-w-0 space-y-3 rounded-xl border p-4 last:col-span-2 xl:last:col-span-1"
              >
                <dt className="text-muted-foreground flex items-center gap-2 text-xs">
                  <metric.icon className="size-3.5 shrink-0" aria-hidden />
                  {metric.label}
                </dt>
                <dd className="text-2xl font-semibold tracking-tight tabular-nums">
                  {metric.value}
                </dd>
              </div>
            ))}
          </dl>
        </CardContent>
      </Card>
    );
  // An arm with no case under the tag has no entry for it, and reads as dashes.
  const sides: { key: string; label: ReactNode; summary: ArmSummary | undefined }[] = arms.map(
    (arm) => ({
      key: arm.id,
      label: <SideLabel agentId={agentId} arm={arm} baseline={baseline} check={check} />,
      summary: arm.failed_alike != null ? undefined : tag === null ? arm.summary : arm.by_tag[tag],
    }),
  );
  if (earlier !== null)
    sides.push({
      key: "earlier",
      label: (
        <>
          {tSide("sideModel", { name: sideName(earlier, tSide), model: earlier.model_label })}
          {" · "}
          <Link
            href={`${ROUTES.AGENTS}/${agentId}/evals/${earlier.run_id}`}
            className="text-muted-foreground underline underline-offset-4"
          >
            {earlier.finished_at
              ? tSide("arms.reusedFrom", { date: formatDateTime(earlier.finished_at, locale) })
              : tSide("arms.reused")}
          </Link>
        </>
      ),
      summary: tag === null ? (baselineSummary ?? undefined) : undefined,
    });
  return (
    <Card>
      <CardHeader>
        <CardTitle>{tag === null ? t("title") : t("titleTag", { tag })}</CardTitle>
      </CardHeader>
      <CardContent
        className="@container min-w-0 overflow-x-auto"
        role="region"
        aria-label={t("title")}
        tabIndex={0}
      >
        <DataTable
          dense
          stackOnNarrow
          rows={sides}
          getRowKey={(side) => side.key}
          columns={[
            {
              key: "side",
              header: t("side"),
              className: "break-words @max-md/table:w-full @max-md/table:font-medium",
              cell: (side) => side.label,
            },
            {
              key: "passRate",
              header: t("passRate"),
              className: HALF,
              cell: ({ summary }) => percent(summary?.pass_rate ?? null, locale),
            },
            {
              key: "criteria",
              header: <span title={t("criteriaHint")}>{t("criteria")}</span>,
              stackedLabel: t("criteria"),
              className: HALF,
              cell: ({ summary }) => percent(summary?.partial_credit ?? null, locale),
            },
            {
              key: "undecided",
              header: live ? t("pending") : t("undecided"),
              className: HALF,
              cell: ({ summary }) =>
                summary === undefined ? "—" : summary.incomplete + summary.ungraded,
            },
            {
              key: "costPerPass",
              header: t("costPerPass"),
              className: HALF,
              cell: ({ summary }) => money.cost(summary?.cost_per_pass_usd ?? null, locale),
            },
            {
              key: "tokens",
              header: t("tokens"),
              className: HALF,
              cell: ({ summary }) =>
                summary === undefined || summary.avg_tokens === null
                  ? "—"
                  : Math.round(summary.avg_tokens),
            },
            {
              key: "latency",
              header: t("latency"),
              className: HALF,
              cell: ({ summary }) =>
                t("p50p95", {
                  p50: seconds(summary?.p50_ms ?? null, locale),
                  p95: seconds(summary?.p95_ms ?? null, locale),
                }),
            },
          ]}
        />
      </CardContent>
    </Card>
  );
}
