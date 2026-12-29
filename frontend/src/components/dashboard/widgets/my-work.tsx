"use client";

import { useTranslations } from "next-intl";

import { FinishedCard, WorkingCard } from "@/components/work/work-cards";
import { taskIsActive, useConversationTasks } from "@/hooks/use-conversation-tasks";

import { WidgetFrame } from "../widget-frame";
import { WidgetEmptyBody, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

const SHOWN = 4;

/** What the person's agents are doing now, then what they finished last. */
export function MyWorkWidget({ title, hint, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.myDay");
  const { data, error, isPending, refetch, stop } = useConversationTasks(null);
  const working = data?.filter(taskIsActive) ?? [];
  const finished = data?.filter((task) => task.status === "completed") ?? [];
  const shown = [...working, ...finished].slice(0, SHOWN);
  return (
    <WidgetFrame
      title={title}
      hint={hint}
      seeAll={seeAll}
      options={options}
      surface="plain"
      quiet={!isPending && !error && shown.length === 0}
    >
      {isPending ? (
        <WidgetSkeleton variant="gallery" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : shown.length === 0 ? (
        <WidgetEmptyBody title={t("noWork")} />
      ) : (
        <ul className="grid gap-4 @min-[36rem]/widget:grid-cols-2 @min-[60rem]/widget:grid-cols-4">
          {shown.map((task) => (
            <li key={task.id} className="grid min-w-0">
              {taskIsActive(task) ? (
                <WorkingCard
                  task={task}
                  stopping={stop.isPending}
                  onStop={() => stop.mutate(task.id)}
                />
              ) : (
                <FinishedCard task={task} />
              )}
            </li>
          ))}
        </ul>
      )}
    </WidgetFrame>
  );
}
