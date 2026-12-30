"use client";

import { Meter } from "@/components/ui/meter";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { useMoney } from "@/components/providers/currency-provider";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import type { CostByAgent } from "@/types/runs";

/**
 * What each agent cost, dearest first, its bar measured against the dearest one.
 * An agent deleted since keeps its card: the money was spent either way.
 */
export function AgentSpendCards({ rows }: { rows: readonly CostByAgent[] }) {
  const t = useTranslations("pages.runs");
  const tc = useTranslations("common");
  const locale = useLocale();
  const { format } = useMoney();
  const dearest = [...rows].sort((a, b) => Number(b.cost_usd) - Number(a.cost_usd));
  const most = Number(dearest[0]?.cost_usd ?? 0);
  return (
    <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {dearest.map((row) => (
        <li
          key={row.agent_id}
          className={cn(
            "bg-card relative rounded-2xl border p-4 transition-colors",
            row.agent_name !== null && "hover:border-foreground/25",
          )}
        >
          {row.agent_name !== null && (
            <Link
              href={`${ROUTES.AGENTS}/${row.agent_id}`}
              aria-label={tc("openNamed", { name: row.agent_name })}
              className="focus-visible:ring-ring absolute inset-0 rounded-[inherit] outline-none focus-visible:ring-2"
            />
          )}
          <div className="pointer-events-none flex items-center gap-3">
            <span aria-hidden>
              <AgentAvatar agentId={row.agent_id} slug={row.agent_slug} size="md" />
            </span>
            <span className="min-w-0 flex-1">
              <span
                className={cn(
                  "block truncate font-semibold",
                  row.agent_name === null && "text-muted-foreground font-normal italic",
                )}
              >
                {row.agent_name ?? t("deletedAgent")}
              </span>
              <span className="text-muted-foreground block truncate text-sm">
                {t("runCount", { count: row.run_count })}
                {row.monthly_cap_usd !== null &&
                  ` · ${t("monthAgainstCap", {
                    spent: format(row.month_to_date_usd, locale),
                    cap: format(row.monthly_cap_usd, locale),
                  })}`}
              </span>
            </span>
            <span className="text-lg font-semibold tabular-nums">
              {format(row.cost_usd, locale)}
              {row.partial_run_count > 0 && (
                <span
                  className="text-muted-foreground pointer-events-auto relative font-normal"
                  title={t("unpricedRuns", { count: row.partial_run_count })}
                >
                  {" +"}
                </span>
              )}
            </span>
          </div>
          <Meter className="mt-4" share={most > 0 ? Number(row.cost_usd) / most : 0} />
        </li>
      ))}
    </ul>
  );
}
