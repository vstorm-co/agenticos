"use client";

import Link from "next/link";
import { Plus } from "lucide-react";
import { useTranslations } from "next-intl";

import { useUsageStats } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import { AgentFace } from "../agent-face";
import { WidgetFrame } from "../widget-frame";
import { useNextStep, WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

const SHOWN = 6;

/**
 * The agents the person talks to, most used first, each a tap from a new chat.
 * With fewer than a full grid, the last place leads to the others.
 */
export function MyTopAgentsWidget({ title, period, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.my-top-agents");
  const { usage, isLoading, isStale, error, refetch } = useUsageStats(
    { from: period.from, to: period.to },
    { scope: "own" },
  );
  const next = useNextStep("my-top-agents");
  const faces = (usage?.by_agent ?? []).slice(0, SHOWN);

  return (
    <WidgetFrame
      title={title}
      seeAll={seeAll}
      seeAllLabel={t("all")}
      options={options}
      isStale={isStale}
    >
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : faces.length === 0 ? (
        <WidgetEmpty widget="my-top-agents" />
      ) : (
        <ul className="grid flex-1 grid-cols-3 content-center gap-x-1.5 gap-y-4 @min-[34rem]/widget:grid-cols-6">
          {faces.map((agent) => (
            <li key={agent.agent_id} className="min-w-0">
              <Link
                href={`${ROUTES.CHAT}?with=${agent.agent_id}`}
                title={agent.name}
                className="hover:bg-foreground/[0.04] focus-visible:ring-ring flex flex-col items-center gap-2 rounded-xl px-1 py-2 outline-none focus-visible:ring-2"
              >
                <AgentFace agentId={agent.agent_id} className="size-12" />
                <span className="w-full truncate text-center text-xs font-medium">
                  {agent.name}
                </span>
              </Link>
            </li>
          ))}
          {next && faces.length < SHOWN ? (
            <li className="min-w-0">
              <Link
                href={next.href}
                className="text-muted-foreground hover:text-foreground flex flex-col items-center gap-2 rounded-xl px-1 py-2 transition-colors"
              >
                <span className="grid size-12 place-items-center rounded-full border border-dashed">
                  <Plus className="size-4" aria-hidden />
                </span>
                <span className="w-full text-center text-xs text-balance">{next.label}</span>
              </Link>
            </li>
          ) : null}
        </ul>
      )}
    </WidgetFrame>
  );
}
