"use client";

import { useState, type ReactNode } from "react";
import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { CapMeter } from "@/components/runs/cap-meter";
import { Skeleton, StepBars } from "@/components/ui";
import { usePermissions } from "@/hooks/use-permissions";
import { useUsageStats } from "@/hooks/use-usage-stats";
import { bucketLabeller, timelineOf } from "@/lib/dashboard/timeline";
import { Perm } from "@/types/permissions";

/** The calendar month a cap is a cap on, in UTC days as the server counts it. */
function thisMonth(): { from: string; to: string } {
  const to = new Date().toISOString().slice(0, 10);
  return { from: `${to.slice(0, 8)}01`, to };
}

/**
 * What an agent has spent this month against the limit it may spend, a bar a day,
 * with the limit itself (`children`) edited where its effect shows. Someone who
 * may not read runs sees the limit alone.
 */
export function AgentSpendCard({
  agentId,
  cap,
  children,
}: {
  agentId: string;
  cap: number | null;
  children: ReactNode;
}) {
  const t = useTranslations("pages.agents");
  const locale = useLocale();
  const { format } = useMoney();
  const { can } = usePermissions();
  const mayRead = can(Perm.runsView);
  const [month] = useState(thisMonth);
  const { usage, isLoading, error } = useUsageStats(month, {
    enabled: mayRead,
    filter: { agentId },
  });
  const spent = usage?.cost?.period_usd ?? null;
  const label = bucketLabeller(usage, locale);
  const against =
    cap === null
      ? t("spentThisMonth")
      : t("spentOfThisMonth", { cap: format(String(cap), locale) });
  return (
    <section
      aria-label={t("monthlySpend")}
      data-tour="agent-limits"
      className="bg-card rounded-2xl border p-5"
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        {mayRead && (
          <div>
            <p className="text-3xl font-semibold tracking-tight tabular-nums">
              {isLoading ? (
                <Skeleton className="h-9 w-24" />
              ) : error || spent === null ? (
                "—"
              ) : (
                format(spent, locale)
              )}
            </p>
            <p className="text-muted-foreground mt-1 text-sm">{against}</p>
          </div>
        )}
        <div className="w-full sm:w-56">{children}</div>
      </div>
      {spent !== null && cap !== null && (
        <div className="mt-4">
          <CapMeter spent={Number(spent)} cap={cap} label={`${format(spent, locale)} ${against}`} />
        </div>
      )}
      <StepBars
        className="mt-5"
        label={t("spendByDay")}
        bars={timelineOf(usage).map((bucket) => ({
          key: bucket.start,
          value: Number(bucket.cost_usd),
          said: `${label(bucket)}: ${format(bucket.cost_usd, locale)}`,
        }))}
      />
    </section>
  );
}
