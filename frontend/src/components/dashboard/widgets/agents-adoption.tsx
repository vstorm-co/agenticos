"use client";

import Link from "next/link";
import { Broom } from "lucide-react";
import { useTranslations } from "next-intl";

import { useAgents } from "@/hooks";
import { useHousekeepingSummary } from "@/hooks/use-housekeeping-findings";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { ROUTES } from "@/lib/constants";
import { runsHref } from "@/lib/runs/filter-params";
import { BarList } from "../primitives/bar-list";
import { WidgetFrame } from "../widget-frame";
import type { DashboardWidgetProps } from "./types";
import { UsageBody } from "./usage-body";

/**
 * Which agents carry the traffic - and how many housekeeping found forgotten.
 * The review link is the half that prompts action: an adopted agent needs
 * nothing, a forgotten one needs either users or archiving, decided on the
 * agents page where every suggestion says why.
 */
export function AgentsAdoptionWidget({
  title,
  hint,
  period,
  seeAll,
  options,
}: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.agents");
  const { agents } = useAgents();
  const { data: summary } = useHousekeepingSummary();
  const toReview = (summary?.items ?? [])
    .filter((item) => item.resource_type === "agent")
    .reduce((total, item) => total + item.count, 0);

  return (
    <WidgetFrame title={title} hint={hint} seeAll={seeAll} options={options}>
      <UsageBody period={period} emptyKey="agents" loadingVariant="bars" options={options}>
        {(usage) => {
          const byAgent = usage.by_agent ?? [];
          // Whether an agent has a picture is not in the usage response - the
          // catalog knows, so the join is free and the card asks for nothing more.
          const hasAvatar = new Map(agents.map((agent) => [agent.id, agent.has_avatar ?? false]));
          // The handle, because that is what the face is drawn from - the usage
          // rows name an agent by id and this is where the id becomes a picture.
          const handles = new Map(agents.map((agent) => [agent.id, agent.slug]));
          return (
            <div className="flex h-full flex-col justify-between gap-3">
              <BarList
                items={byAgent.slice(0, 5).map((row) => ({
                  label: row.name,
                  value: row.runs,
                  href: runsHref({ period, agentId: row.agent_id }),
                  icon: (
                    <AgentAvatar
                      agentId={row.agent_id}
                      slug={handles.get(row.agent_id) ?? ""}
                      hasAvatar={hasAvatar.get(row.agent_id) ?? false}
                      size="sm"
                      className="h-5 w-5"
                    />
                  ),
                }))}
              />
              {toReview > 0 && (
                <Link
                  href={`${ROUTES.AGENTS}?show=review`}
                  className="text-muted-foreground hover:text-foreground inline-flex items-center gap-1.5 text-xs"
                >
                  <Broom aria-hidden className="text-warning h-3.5 w-3.5" />
                  {t("toReview", { count: toReview })}
                </Link>
              )}
            </div>
          );
        }}
      </UsageBody>
    </WidgetFrame>
  );
}
