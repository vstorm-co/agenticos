"use client";

import { useMoney } from "@/components/providers/currency-provider";

import { useLocale, useTranslations } from "next-intl";

import { formatMs } from "@/components/dashboard/format";
import { ErrorState } from "@/components/states";
import {
  Badge,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Skeleton,
} from "@/components/ui";
import { useVersionUsage } from "@/hooks";
import { useAgentCard } from "@/hooks/use-agent-card";
import type { Period } from "@/lib/dashboard/period";
import { heldFigures } from "@/lib/query-freshness";
import { completedShare, formatCompletedShare, versionTally } from "@/lib/run-outcomes";
import type { VersionUsageRow } from "@/types/stats";

/**
 * Per-version summary for the agent the Runs tab is narrowed to.
 *
 * One card per version that ran in the window: how many runs it served, the
 * share that completed, its cost per run, and its p95. The completed share is
 * the shared `completedShare` - `completed / total` with nothing excluded - so
 * it prints as the same number the dashboard's Outcomes card shows over the
 * same rows, which is the whole point of §8a.4: two screens reading one
 * `by_status` must not drift apart under one word.
 *
 * Runs count what the agent did as somebody's delegate too, so a specialist
 * used only as a delegate is not left with an empty strip, unless the list below
 * leaves those out; cost per run is an average of the agent's own rows, so it never
 * counts a delegation twice the way a sum across a parent and its child would
 * (activity-plan.md §2a, §6).
 */
export function VersionStrip({
  agentId,
  period,
  delegatedShown = true,
}: {
  agentId: string;
  period: Period;
  delegatedShown?: boolean;
}) {
  const t = useTranslations("pages.runs");
  const { byVersion, isLoading, isStale, error, refetch } = useVersionUsage(agentId, period, {
    delegated: delegatedShown,
  });
  const { data: agent } = useAgentCard(agentId);
  const currentVersionId = agent?.current_version_id ?? null;

  // The empty window is the one state with nothing to frame, so it collapses to
  // nothing. Loading and error keep the card's shell - title and caption over a
  // skeleton or the failure - so the block holds its height as it resolves
  // rather than jumping shape under the table.
  if (!isLoading && !error && byVersion.length === 0) {
    return null;
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("versionsTitle")}</CardTitle>
        <CardDescription>
          {t("versionsCaption", { delegated: delegatedShown ? "yes" : "no" })}
        </CardDescription>
      </CardHeader>
      <CardContent>
        {isLoading ? (
          <Skeleton className="h-28 w-full" />
        ) : error ? (
          <ErrorState
            title={t("versionStripCouldNot")}
            description={t("theseRunsHappenedThe")}
            cta={{ label: t("tryAgain"), onClick: () => void refetch() }}
          />
        ) : (
          <div {...heldFigures(isStale, "grid gap-3 sm:grid-cols-2 lg:grid-cols-3")}>
            {byVersion.map((row) => (
              <VersionCard
                key={row.agent_version_id ?? "deleted"}
                row={row}
                isCurrent={
                  row.agent_version_id !== null && row.agent_version_id === currentVersionId
                }
              />
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function VersionCard({ row, isCurrent }: { row: VersionUsageRow; isCurrent: boolean }) {
  const t = useTranslations("pages.runs");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const label = row.version !== null ? `v${row.version}` : t("deletedVersion");
  const share = formatCompletedShare(completedShare(versionTally(row)), locale);
  const costPerRun = row.avg_cost_usd !== null ? formatMoney(row.avg_cost_usd, locale) : "—";

  return (
    <div className="border-border space-y-2 rounded-lg border p-3">
      <div className="flex items-center gap-2">
        <span className="text-foreground text-sm font-medium tabular-nums">{label}</span>
        {isCurrent && <Badge variant="secondary">{t("currentVersion")}</Badge>}
      </div>
      <p className="text-muted-foreground text-xs">{t("runCount", { count: row.runs })}</p>
      <dl className="flex flex-wrap gap-x-3 gap-y-2 text-xs">
        <Stat value={share} label={t("perVersionCompleted")} />
        <Stat value={costPerRun} label={t("perVersionCostPerRun")} />
        <Stat value={formatMs(row.p95_ms, locale)} label={t("perVersionLatency")} />
      </dl>
    </div>
  );
}

function Stat({ value, label }: { value: string; label: string }) {
  return (
    <div className="space-y-0.5">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="text-foreground font-medium tabular-nums">{value}</dd>
    </div>
  );
}
