"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { useAgents, usePermissions, useUsageStats } from "@/hooks";
import { useAuthStore } from "@/stores";
import { agentTag, filterAgentRows, myAgentsPolicy } from "@/lib/dashboard/my-agents";
import { ROUTES } from "@/lib/constants";
import { WidgetFrame } from "../widget-frame";

import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { Button } from "@/components/ui";
import { CardRows } from "../primitives/card-rows";
import type { DashboardWidgetProps } from "./types";

/**
 * The caller's agents - and only as much as their permissions say. Three
 * inner checks, all from the same injected policy: without agents:edit the
 * list narrows to what was shared, run counts render only under runs:view
 * (and only then is the usage query even issued), and the chat link only
 * under agents:run - a control the caller may not use is not rendered.
 */
export function MyAgentsWidget({ title, period, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.my-agents");
  const { can } = usePermissions();
  const userId = useAuthStore((state) => state.user?.id ?? null);
  const policy = myAgentsPolicy(can);
  const { agents, isLoading, error, refetch } = useAgents();
  const usage = useUsageStats(
    { from: period.from, to: period.to },
    { enabled: policy.showRunCounts },
  );
  const runCounts = new Map((usage.usage?.by_agent ?? []).map((row) => [row.agent_id, row.runs]));

  // Most used first, which is the question "Agents you use most" answered
  // beside this card before the two were one.
  const rows = filterAgentRows(agents, policy, userId)
    .map((agent, index) => ({ agent, index, runs: runCounts.get(agent.id) ?? 0 }))
    .sort((a, b) => b.runs - a.runs || a.index - b.index)
    .map(({ agent }) => agent)
    .slice(0, 4);

  return (
    <WidgetFrame
      title={title}
      seeAll={seeAll}
      options={options}
      isStale={policy.showRunCounts && usage.isStale}
    >
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : rows.length === 0 ? (
        <WidgetEmpty widget="my-agents" />
      ) : (
        <CardRows
          next="my-agents"
          rows={rows.map((agent) => ({
            id: agent.id,
            mark: (
              <AgentAvatar
                agentId={agent.id}
                slug={agent.slug}
                hasAvatar={agent.has_avatar ?? false}
                size="md"
                colorSlot={agent.avatar_color}
              />
            ),
            title: agent.name,
            sub: [
              policy.showRunCounts ? t("runs", { count: runCounts.get(agent.id) ?? 0 }) : null,
              agentTag(agent, userId) === "shared" ? t("shared") : null,
            ]
              .filter(Boolean)
              .join(" · "),
            href: ROUTES.AGENT_DETAIL(agent.id),
            end: policy.showOpenChat ? (
              <Button asChild size="sm" variant="secondary">
                <Link
                  href={`${ROUTES.CHAT}?with=${encodeURIComponent(agent.id)}`}
                  aria-label={t("openChatWith", { agent: agent.name })}
                >
                  {t("openChat")}
                </Link>
              </Button>
            ) : null,
          }))}
        />
      )}
    </WidgetFrame>
  );
}
