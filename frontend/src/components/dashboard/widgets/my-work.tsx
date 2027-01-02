"use client";

import { useLocale, useTranslations } from "next-intl";

import { plainText } from "@/components/work/work-cards";
import { taskIsActive, useConversationTasks } from "@/hooks/use-conversation-tasks";
import { ROUTES } from "@/lib/constants";
import { timeAgo } from "@/lib/utils";
import { AgentFace } from "../agent-face";
import { CardRows } from "../primitives/card-rows";
import { StatusWord } from "../primitives/status-list";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

const SHOWN = 4;

/** What agents are doing for the person, then what they finished, by its first line. */
export function MyWorkWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("chat.backgroundTasks");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const { data, error, isPending, refetch } = useConversationTasks(null);
  const shown = [
    ...(data?.filter(taskIsActive) ?? []),
    ...(data?.filter((task) => task.status === "completed") ?? []),
  ].slice(0, SHOWN);

  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      {isPending ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : shown.length === 0 ? (
        <WidgetEmpty widget="my-work" />
      ) : (
        <CardRows
          next="my-work"
          rows={shown.map((task) => {
            const when = timeAgo(task.created_at, tTime, locale);
            const active = taskIsActive(task);
            const waits = task.status === "awaiting_approval" || task.status === "awaiting_answer";
            return {
              id: task.id,
              mark: <AgentFace agentId={task.agent_id} className="size-8" />,
              title: task.title,
              sub: active ? (
                <StatusWord tone={waits ? "warn" : "ok"}>{t(`status.${task.status}`)}</StatusWord>
              ) : task.outcome ? (
                plainText(task.outcome)
              ) : (
                when
              ),
              href: `${ROUTES.CHAT}?id=${encodeURIComponent(task.conversation_id)}`,
            };
          })}
        />
      )}
    </WidgetFrame>
  );
}
