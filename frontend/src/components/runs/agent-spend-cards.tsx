"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { useMoney } from "@/components/providers/currency-provider";
import { UnpricedMark } from "@/components/runs/unpriced-mark";
import { Meter } from "@/components/ui/meter";
import type { Period } from "@/lib/dashboard/period";
import type { AgentSpend } from "@/lib/runs/agent-spend";
import { runsHref } from "@/lib/runs/filter-params";
import { cn } from "@/lib/utils";

/**
 * The runs an agent's card counts: its own, or the platform's where that is all there
 * was. An agent that is here only for its month has none to open.
 */
function runsOf(row: AgentSpend, period: Period, groupId?: string): string | null {
  if (row.run_count === 0) return null;
  const link = { period, agentId: row.agent_id };
  return row.ownRuns > 0
    ? runsHref({ ...link, delegated: "hide", filters: { groupId } })
    : runsHref({ ...link, filters: { groupId, source: "platform_work" } });
}

/**
 * What each agent cost, dearest first, its bar measured against the dearest one. What
 * the platform did under its name is said apart and is not in the figure.
 * An agent deleted since keeps its card: the money was spent either way.
 */
export function AgentSpendCards({
  rows,
  period,
  groupId,
}: {
  rows: readonly AgentSpend[];
  period: Period;
  groupId?: string;
}) {
  const t = useTranslations("pages.runs");
  const locale = useLocale();
  const money = useMoney();
  const most = Number(rows[0]?.ownCost ?? 0);
  return (
    <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {rows.map((row) => {
        const name = row.agent_name ?? t("deletedAgent");
        const href = runsOf(row, period, groupId);
        return (
          <li
            key={row.agent_id}
            className={cn(
              "bg-card relative rounded-2xl border p-4 transition-colors",
              href !== null && "hover:border-foreground/25",
            )}
          >
            <div className="flex items-center gap-3">
              <span aria-hidden>
                <AgentAvatar
                  agentId={row.agent_id}
                  slug={row.agent_slug}
                  hasAvatar={row.agent_has_avatar}
                  colorSlot={row.agent_avatar_color}
                  size="md"
                />
              </span>
              <span className="min-w-0 flex-1">
                <span
                  className={cn(
                    "block truncate font-semibold",
                    row.agent_name === null && "text-muted-foreground font-normal italic",
                  )}
                >
                  {href === null ? (
                    name
                  ) : (
                    <Link
                      href={href}
                      className="focus-visible:after:ring-ring outline-none after:absolute after:inset-0 after:rounded-2xl focus-visible:after:ring-2"
                    >
                      {name}
                    </Link>
                  )}
                </span>
                <span className="text-muted-foreground block truncate text-sm">
                  {t("runCount", { count: row.ownRuns })}
                  {row.monthly_cap_usd !== null &&
                    ` · ${t("monthAgainstCap", {
                      spent: money.format(row.month_to_date_usd, locale),
                      cap: money.format(row.monthly_cap_usd, locale),
                    })}`}
                </span>
              </span>
              <span className="relative text-lg font-semibold tabular-nums">
                {money.cost(row.ownCost, locale)}
                {row.ownUnpriced > 0 && (
                  <UnpricedMark why={t("unpricedRuns", { count: row.ownUnpriced })} />
                )}
              </span>
            </div>
            <Meter className="mt-4" share={most > 0 ? Number(row.ownCost) / most : 0} />
            {Number(row.platformCost) > 0 && (
              <p className="text-muted-foreground mt-3 flex justify-between gap-3 text-sm">
                <span className="truncate">{t("platformWork")}</span>
                <span className="relative tabular-nums">
                  {money.cost(row.platformCost, locale)}
                  {row.platformUnpriced > 0 && (
                    <UnpricedMark why={t("unpricedRuns", { count: row.platformUnpriced })} />
                  )}
                </span>
              </p>
            )}
          </li>
        );
      })}
    </ul>
  );
}
