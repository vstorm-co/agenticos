"use client";

import { useLocale, useTranslations } from "next-intl";
import { taskIsActive, useConversationTasks } from "@/hooks/use-conversation-tasks";
import { WidgetFrame } from "../widget-frame";
import { WidgetSkeleton, WidgetErrorBody, WidgetEmpty } from "../widget-states";
import { Square } from "lucide-react";
import { Button } from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import { timeAgo } from "@/lib/utils";
import { AgentFace } from "../agent-face";
import { CardRows } from "../primitives/card-rows";
import { StatusWord } from "../primitives/status-list";
import type { DashboardWidgetProps } from "./types";

const SHOWN = 4;

export function BackgroundTasksWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("chat.backgroundTasks");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const state = useConversationTasks(null);
  const working = state.data?.filter(taskIsActive) ?? [];
  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      {state.isPending ? (
        <WidgetSkeleton />
      ) : state.error || !state.data ? (
        <WidgetErrorBody onRetry={() => void state.refetch()} />
      ) : working.length === 0 ? (
        <WidgetEmpty widget="background-tasks" />
      ) : (
        <CardRows
          rows={working.slice(0, SHOWN).map((task) => {
            const waits = task.status === "awaiting_approval" || task.status === "awaiting_answer";
            return {
              id: task.id,
              mark: <AgentFace agentId={task.agent_id} className="size-8" />,
              title: task.title,
              sub: timeAgo(task.created_at, tTime, locale),
              href: `${ROUTES.CHAT}?id=${encodeURIComponent(task.conversation_id)}`,
              end: waits ? (
                <StatusWord tone="warn">{t(`status.${task.status}`)}</StatusWord>
              ) : (
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={state.stop.isPending}
                  aria-label={t("stop", { title: task.title })}
                  onClick={() => state.stop.mutate(task.id)}
                >
                  <Square aria-hidden />
                </Button>
              ),
            };
          })}
        />
      )}
    </WidgetFrame>
  );
}
