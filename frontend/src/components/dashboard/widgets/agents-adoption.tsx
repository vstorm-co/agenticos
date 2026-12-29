"use client";

import { useTranslations } from "next-intl";

import { useAgents } from "@/hooks";
import { runsHref } from "@/lib/runs/filter-params";
import { AgentFace } from "../agent-face";
import { BarList } from "../primitives/bar-list";
import { WidgetFrame } from "../widget-frame";
import type { DashboardWidgetProps } from "./types";
import { UsageBody } from "./usage-body";

const SHOWN = 5;

/** The agents with the most runs in the window, and how many ran at all. */
export function AgentsAdoptionWidget({ title, period, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.agents");
  return (
    <WidgetFrame
      title={title}
      suffix={t("byRuns")}
      seeAll={seeAll}
      seeAllLabel={t("all")}
      options={options}
    >
      <UsageBody widget="agents" period={period} options={options}>
        {(usage) => <Ranking period={period} rows={usage.by_agent ?? []} />}
      </UsageBody>
    </WidgetFrame>
  );
}

function Ranking({
  rows,
  period,
}: {
  rows: { agent_id: string; name: string; runs: number }[];
  period: DashboardWidgetProps["period"];
}) {
  const t = useTranslations("dashboard.widgets.agents");
  const { agents } = useAgents();
  const ran = new Set(rows.map((row) => row.agent_id));
  const idle = agents.filter((agent) => agent.status === "published" && !ran.has(agent.id)).length;
  return (
    <>
      <BarList
        next="agents"
        items={rows.slice(0, SHOWN).map((row) => ({
          label: row.name,
          value: row.runs,
          href: runsHref({ period, agentId: row.agent_id }),
          icon: <AgentFace agentId={row.agent_id} className="size-7" />,
        }))}
      />
      {idle > 0 && rows.length >= SHOWN ? (
        <p className="text-muted-foreground mt-auto pt-2 text-xs">{t("idle", { count: idle })}</p>
      ) : null}
    </>
  );
}
