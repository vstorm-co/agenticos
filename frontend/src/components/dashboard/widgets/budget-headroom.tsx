"use client";

import { useMoney } from "@/components/providers/currency-provider";

import { useLocale, useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { Figure } from "@/components/ui";

import { useAgents, useOrganizationList, usePermissions, useSpend } from "@/hooks";
import { useOrgStore } from "@/stores";
import { ROUTES } from "@/lib/constants";
import { MARK_CLASS, QUIET_SURFACE } from "@/lib/dashboard/system";
import { cn } from "@/lib/utils";
import { Perm } from "@/types/permissions";

import { WidgetFrame } from "../widget-frame";
import { WidgetEmptyBody, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/**
 * How close the month is to its caps - the cause the outcomes donut only
 * shows the symptom of. Both figures are calendar-month by design (a cap is
 * monthly), so this card deliberately ignores the period filter. Per-agent
 * bars appear for agents whose published spec carries its own cap.
 *
 * Its "see all" is computed rather than taken from the registry, because the
 * page worth reaching from here is the one holding the cap, and that path
 * carries the organization's id. Raising the cap is still somewhere else -
 * this is navigation, not a budget-request flow.
 */
/** As many capped agents as a two-row card holds under the organization's bar. */
const SHOWN_AGENTS = 2;

export function BudgetHeadroomWidget({ title, hint, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.budget-headroom");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const organizations = useOrganizationList();
  const { spend, isLoading, error, refetch } = useSpend();
  const { agents } = useAgents();
  const { can } = usePermissions();
  // Whoever opens the tab with the cap. The link takes anybody else to Members.
  const opensCap = can(Perm.budgetsManage) || can(Perm.approvalsDecide) || can(Perm.orgSettings);

  const organization =
    organizations.data?.find((candidate) => candidate.id === activeOrgId) ??
    organizations.data?.[0];
  const cap =
    organization?.monthly_budget_usd != null ? Number(organization.monthly_budget_usd) : null;
  const used = Number(spend?.month_to_date_usd ?? 0);

  const perAgentUsed = new Map<string, number>();
  for (const row of spend?.by_agent ?? []) {
    perAgentUsed.set(row.agent_id, (perAgentUsed.get(row.agent_id) ?? 0) + Number(row.cost_usd));
  }
  const share = (agent: (typeof agents)[number]) =>
    (perAgentUsed.get(agent.id) ?? 0) / (agent.budget_monthly_usd || 1);
  // Closest to its cap first, and only as many as the card holds: a list of
  // every capped agent ran out of the card and was cut off at its edge.
  const capped = agents
    .filter((agent) => agent.budget_monthly_usd !== null && agent.budget_monthly_usd !== undefined)
    .sort((a, b) => share(b) - share(a));
  const shown = capped.slice(0, SHOWN_AGENTS);

  return (
    <WidgetFrame
      title={title}
      hint={hint}
      seeAll={organization && opensCap ? ROUTES.ORG_SETTINGS(organization.id) : undefined}
      options={options}
    >
      {isLoading || organizations.isLoading ? (
        <WidgetSkeleton variant="chart" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : cap === null ? (
        <WidgetEmptyBody title={t("empty.title")} description={t("empty.description")} />
      ) : (
        <div className="flex h-full flex-col justify-between gap-3">
          <div>
            <Figure
              value={`${Math.round((used / cap) * 100)}%`}
              caption={t("headline", {
                cap: formatMoney(cap, locale),
                left: formatMoney(Math.max(cap - used, 0), locale),
              })}
            />
            <HeadroomBar used={used} cap={cap} className="mt-3" />
          </div>
          {shown.length > 0 ? (
            <div className="space-y-2">
              {shown.map((agent) => {
                const agentCap = agent.budget_monthly_usd ?? 0;
                const agentUsed = perAgentUsed.get(agent.id) ?? 0;
                return (
                  <div key={agent.id} className="text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-muted-foreground flex min-w-0 items-center gap-2">
                        <AgentAvatar
                          agentId={agent.id}
                          slug={agent.slug}
                          hasAvatar={agent.has_avatar}
                          colorSlot={agent.avatar_color}
                          size="sm"
                        />
                        <span className="truncate">{agent.name}</span>
                      </span>
                      <span className="text-foreground shrink-0 tabular-nums">
                        {formatMoney(agentUsed, locale)} / {formatMoney(agentCap, locale)}
                      </span>
                    </div>
                    <HeadroomBar used={agentUsed} cap={agentCap} className="mt-1" />
                  </div>
                );
              })}
              {capped.length > shown.length && (
                <p className="text-muted-foreground text-xs">
                  {t("moreCapped", { count: capped.length - shown.length })}
                </p>
              )}
            </div>
          ) : null}
        </div>
      )}
    </WidgetFrame>
  );
}

/**
 * A meter, not a bar in a list: its fill changes hue as the month fills up, so
 * the track stays the neutral quiet surface. A track in the fill's own hue is
 * the rule where the fill has one hue - it would fight a red fill here.
 */
export function HeadroomBar({
  used,
  cap,
  className,
}: {
  used: number;
  cap: number;
  className?: string;
}) {
  const share = cap > 0 ? Math.min(used / cap, 1) : 0;
  return (
    <div className={cn("h-2 overflow-hidden rounded-r-sm", QUIET_SURFACE, className)}>
      <div
        className={cn(
          "h-full rounded-r-sm",
          share >= 0.9 ? "bg-destructive" : share >= 0.7 ? "bg-warning" : MARK_CLASS,
        )}
        style={{ width: `${share * 100}%` }}
      />
    </div>
  );
}
