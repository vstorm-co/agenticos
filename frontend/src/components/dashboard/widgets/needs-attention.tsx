"use client";

import { useTranslations } from "next-intl";

import { ImproveLink } from "@/components/agents/improve-link";
import { Button } from "@/components/ui";
import { useAgentAttention } from "@/hooks";
import { attentionParts } from "@/lib/attention";
import { ROUTES } from "@/lib/constants";
import { AgentFace } from "../agent-face";
import { CardRows } from "../primitives/card-rows";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** How many a card lists; the agents with the most come first. */
const SHOWN = 5;

/**
 * The agents to look at in the period: answers rated down, their own runs
 * failed, an eval suite failing - each with what it counts, and Improve for
 * whoever may edit it. Counts only; what was said stays with each run.
 */
export function NeedsAttentionWidget({ title, period, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.needs-attention");
  const tParts = useTranslations("attention");
  const { agents, isLoading, isStale, error, refetch } = useAgentAttention({
    from: period.from,
    to: period.to,
  });

  return (
    <WidgetFrame title={title} options={options} isStale={isStale}>
      {isLoading ? (
        <WidgetSkeleton rows={SHOWN} />
      ) : error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : agents.length === 0 ? (
        <WidgetEmpty widget="needs-attention" />
      ) : (
        <CardRows
          rows={agents.slice(0, SHOWN).map((item) => ({
            id: item.agent_id,
            mark: <AgentFace agentId={item.agent_id} className="size-8" />,
            title: item.name,
            sub: attentionParts(item, tParts).join(", "),
            href: `${ROUTES.AGENT_DETAIL(item.agent_id)}?tab=evals`,
            end: item.can_edit ? (
              <Button asChild size="sm" variant="secondary">
                <ImproveLink agentId={item.agent_id}>{t("improve")}</ImproveLink>
              </Button>
            ) : null,
          }))}
        />
      )}
    </WidgetFrame>
  );
}
