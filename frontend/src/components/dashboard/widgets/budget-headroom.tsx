"use client";

import { useMoney } from "@/components/providers/currency-provider";

import { useLocale, useTranslations } from "next-intl";

import { useAgents, useOrganizationList, usePermissions, useSpend } from "@/hooks";
import { useOrgStore } from "@/stores";
import { ROUTES } from "@/lib/constants";
import { Perm } from "@/types/permissions";

import { EntityAvatar } from "@/components/ui";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { AgentFace } from "../agent-face";
import { CapMeter } from "./spend";
import type { DashboardWidgetProps } from "./types";

/**
 * How close the month is to its caps - the cause the outcomes card only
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
const SHOWN_AGENTS = 3;

export function BudgetHeadroomWidget({ title, options }: DashboardWidgetProps) {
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
      seeAll={organization && opensCap ? ROUTES.ORG_SETTINGS(organization.id) : undefined}
      options={options}
    >
      {isLoading || organizations.isLoading ? (
        <WidgetSkeleton shape="bars" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : cap === null ? (
        <WidgetEmpty widget="budget-headroom" />
      ) : (
        <ul>
          {[
            {
              id: "organization",
              name: organization?.name ?? "",
              used,
              cap,
              mark: organization ? (
                <EntityAvatar
                  seed={organization.id}
                  name={organization.name}
                  imageSrc={`/api/orgs/${organization.id}/avatar?v=${organization.updated_at ?? ""}`}
                  hasImage={!!organization.avatar_url}
                  colorSlot={organization.avatar_color}
                  className="size-7 text-xs"
                  ariaHidden
                />
              ) : null,
            },
            ...shown.map((agent) => ({
              id: agent.id,
              name: agent.name,
              used: perAgentUsed.get(agent.id) ?? 0,
              cap: agent.budget_monthly_usd ?? 0,
              mark: <AgentFace agentId={agent.id} className="size-7" />,
            })),
          ].map((row) => (
            <li key={row.id} className="py-2">
              <div className="flex min-h-9 items-center gap-3 text-sm">
                {row.mark}
                <span className="min-w-0 flex-1 truncate font-medium">{row.name}</span>
                <span className="text-muted-foreground shrink-0 tabular-nums">
                  {t("ofCap", {
                    used: formatMoney(row.used, locale),
                    cap: formatMoney(row.cap, locale),
                  })}
                </span>
              </div>
              <CapMeter used={row.used} cap={row.cap} label={row.name} className="mt-1" />
            </li>
          ))}
        </ul>
      )}
    </WidgetFrame>
  );
}
