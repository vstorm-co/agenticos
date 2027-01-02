"use client";

import { useLocale, useTranslations } from "next-intl";
import type { ReactNode } from "react";

import { useMoney } from "@/components/providers/currency-provider";
import { SpendPartsHelp } from "@/components/runs/spend-parts-help";
import { AnimatedAmount } from "@/components/ui";
import { Meter } from "@/components/ui/meter";
import { ProviderIcon } from "@/components/vault/provider-icon";
import { useOrganizationList, useProviderCatalog, useSpend } from "@/hooks";
import { resolvePreset } from "@/lib/dashboard/period";
import { agentSpend } from "@/lib/runs/agent-spend";
import { cardRunsHref, runsHref } from "@/lib/runs/filter-params";
import { useOrgStore } from "@/stores";
import type { CostSummary } from "@/types/runs";
import type { UsageStats } from "@/types/stats";
import { AgentFace } from "../agent-face";
import { BarList } from "../primitives/bar-list";
import { CardFigure } from "../primitives/card-figure";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";
import { ranNothing, UsageBody } from "./usage-body";

/** Evals, indexing and platform work cost money without being counted as runs. */
function costNothing(usage: UsageStats): boolean {
  return ranNothing(usage) && !(Number(usage.cost?.period_usd) > 0);
}

const SHOWN = 3;

/**
 * What the organization spent this calendar month against its cap, and the
 * agents that spent the most.
 *
 * The month does not move with the page's period, because a cap and an invoice
 * are monthly. Narrowed - to a group, an agent, a person or a period of its own -
 * the card answers for that instead, by provider, from the usage figures.
 */
export function SpendWidget(props: DashboardWidgetProps) {
  const { title, options, period } = props;
  const narrowed =
    options?.groupId || options?.agentId || options?.userId || options?.period || false;
  return (
    <WidgetFrame
      title={title}
      seeAll={cardRunsHref({ period, card: options, tab: "spend" })}
      options={options}
    >
      {narrowed ? (
        <UsageBody widget="spend" isEmpty={costNothing} period={period} options={options}>
          {(usage) => <WindowCosts usage={usage} period={period} groupId={options?.groupId} />}
        </UsageBody>
      ) : (
        <MonthCosts period={period} />
      )}
    </WidgetFrame>
  );
}

function MonthCosts({ period }: Pick<DashboardWidgetProps, "period">) {
  const t = useTranslations("dashboard.widgets.spend");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const organizations = useOrganizationList();
  const { spend, isLoading, error, refetch } = useSpend();
  if (isLoading) return <WidgetSkeleton shape="rank" />;
  if (error || !spend) return <WidgetErrorBody onRetry={() => void refetch()} />;

  const cap = Number(
    organizations.data?.find((organization) => organization.id === activeOrgId)
      ?.monthly_budget_usd ?? 0,
  );
  const used = Number(spend.month_to_date_usd);
  const agents = priciest(spend);
  if (used === 0 && agents.length === 0) return <WidgetEmpty widget="spend" />;
  return (
    <>
      <Amount value={spend.month_to_date_usd}>
        {cap > 0 ? t("ofCap", { cap: formatMoney(cap, locale) }) : t("thisMonth")}{" "}
        <SpendPartsHelp period={period} />
      </Amount>
      {cap > 0 ? <CapMeter used={used} cap={cap} label={t("capUsed")} className="mt-3" /> : null}
      {agents.length > 0 ? (
        <>
          <h4 className="text-muted-foreground mt-4 mb-1 text-xs">{t("priciest")}</h4>
          <BarList
            items={agents.map(({ id, name, cost }) => ({
              label: name,
              value: cost,
              display: formatMoney(cost, locale),
              icon: <AgentFace agentId={id} className="size-7" />,
              href: runsHref({ agentId: id, period: resolvePreset("30d"), delegated: "hide" }),
            }))}
          />
        </>
      ) : null}
    </>
  );
}

/** What each agent's own runs cost, dearest first; platform work under its name is not its bill. */
function priciest(spend: CostSummary): { id: string; name: string; cost: number }[] {
  return agentSpend(spend.by_agent)
    .map((agent) => ({
      id: agent.agent_id,
      name: agent.agent_name ?? agent.agent_slug,
      cost: Number(agent.ownCost),
    }))
    .filter((agent) => agent.cost > 0)
    .slice(0, SHOWN);
}

function WindowCosts({
  usage,
  period,
  groupId,
}: {
  usage: UsageStats;
  period: DashboardWidgetProps["period"];
  groupId?: string;
}) {
  const t = useTranslations("dashboard.widgets.spend");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const { data: catalog } = useProviderCatalog();
  const names = new Map((catalog?.items ?? []).map((entry) => [entry.id, entry.name]));
  const providers = usage.cost?.by_provider ?? [];
  return (
    <>
      <Amount value={usage.cost?.period_usd}>
        {t("inPeriod")} <SpendPartsHelp period={period} groupId={groupId} />
      </Amount>
      <div className="mt-3">
        <BarList
          items={providers.slice(0, SHOWN + 1).map((row) => ({
            label:
              row.provider === null ? t("notRecorded") : (names.get(row.provider) ?? row.provider),
            value: Number(row.cost_usd),
            display: formatMoney(row.cost_usd, locale),
            icon:
              row.provider === null ? undefined : (
                <ProviderIcon provider={row.provider} className="size-5" />
              ),
          }))}
          next="spend"
        />
      </div>
    </>
  );
}

function Amount({ value, children }: { value: string | null | undefined; children: ReactNode }) {
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  return (
    <CardFigure value={<AnimatedAmount value={value} label={formatMoney(value, locale)} />}>
      {children}
    </CardFigure>
  );
}

/** How much of a cap is gone: grey, amber from 80%, red once it is all but spent. */
export function CapMeter({
  used,
  cap,
  label,
  className,
}: {
  used: number;
  cap: number;
  label?: string;
  className?: string;
}) {
  const share = cap > 0 ? used / cap : 0;
  return (
    <Meter
      share={share}
      label={label}
      className={className}
      fill={share >= 0.95 ? "bg-destructive" : share >= 0.8 ? "bg-warning" : undefined}
    />
  );
}
