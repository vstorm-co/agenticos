"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";

import { useAgents } from "@/hooks";
import { seedPastel } from "@/lib/avatar-blob";
import { resolveStyle } from "@/lib/dashboard/registry";
import { cardRunsHref } from "@/lib/runs/filter-params";
import { AgentFace } from "../agent-face";
import { BarList } from "../primitives/bar-list";
import { SplitList } from "../primitives/split-list";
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
        {(usage) => (
          <Ranking
            period={period}
            options={options}
            onDuty={usage.agents_on_duty ?? []}
            rows={usage.by_agent ?? []}
            split={resolveStyle("agents", options?.style) === "donut"}
          />
        )}
      </UsageBody>
    </WidgetFrame>
  );
}

function Ranking({
  rows,
  onDuty,
  period,
  options,
  split,
}: {
  /** One bar shared between the agents, rather than one for each. */
  split: boolean;
  rows: { agent_id: string; name: string; runs: number }[];
  /** Agents a watch checks with: on duty, though a check that finds nothing is no run. */
  onDuty: readonly string[];
  period: DashboardWidgetProps["period"];
  options: DashboardWidgetProps["options"];
}) {
  const t = useTranslations("dashboard.widgets.agents");
  const { agents } = useAgents();
  const ran = new Set([...rows.map((row) => row.agent_id), ...onDuty]);
  const idle = agents.filter((agent) => agent.status === "published" && !ran.has(agent.id)).length;
  return (
    <>
      {split && rows.length > 1 ? (
        <SplitList
          parts={rows.slice(0, SHOWN).map((row) => ({
            id: row.agent_id,
            label: (
              <Link
                href={cardRunsHref({ period, card: options, agentId: row.agent_id })}
                className="font-medium hover:underline"
              >
                {row.name}
              </Link>
            ),
            value: row.runs,
            color: seedPastel(
              agents.find((agent) => agent.id === row.agent_id)?.slug ?? row.agent_id,
            ),
            icon: <AgentFace agentId={row.agent_id} className="size-7" />,
          }))}
        />
      ) : (
        <BarList
          next="agents"
          items={rows.slice(0, SHOWN).map((row) => ({
            label: row.name,
            value: row.runs,
            href: cardRunsHref({ period, card: options, agentId: row.agent_id }),
            icon: <AgentFace agentId={row.agent_id} className="size-7" />,
          }))}
        />
      )}
      {idle > 0 && rows.length >= SHOWN ? (
        <p className="text-muted-foreground mt-auto pt-2 text-xs">{t("idle", { count: idle })}</p>
      ) : null}
    </>
  );
}
