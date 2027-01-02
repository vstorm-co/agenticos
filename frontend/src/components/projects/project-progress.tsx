"use client";

import { useLocale, useTranslations } from "next-intl";

import { Progress } from "@/components/ui/progress";
import { cn, timeAgo } from "@/lib/utils";
import type { Project } from "@/types/projects";

/** How many of the board's tasks are done; nothing for a project without tasks. */
export function ProjectProgress({
  project,
  said = true,
  className,
}: {
  project: Project;
  /** Whether the count is written beside the bar, or already said above it. */
  said?: boolean;
  className?: string;
}) {
  const t = useTranslations("projects");
  const total = project.task_count ?? 0;
  if (total === 0) return null;
  const done = project.tasks_done ?? 0;
  const label = t("tasksDone", { done, total });
  return (
    <span className={cn("flex items-center gap-3", className)}>
      <Progress
        value={done}
        max={total}
        aria-label={label}
        className="[&>*]:bg-success h-1.5 min-w-0 flex-1"
      />
      {said && (
        <span aria-hidden className="text-muted-foreground shrink-0 text-xs tabular-nums">
          {label}
        </span>
      )}
    </span>
  );
}

/** The one thing worth knowing about a project before it is opened. */
export function ProjectStatus({ project, className }: { project: Project; className?: string }) {
  const t = useTranslations("projects");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const waiting = project.tasks_waiting ?? 0;
  const [dot, text] =
    waiting > 0
      ? ["bg-warning", t("tasksWaiting", { count: waiting })]
      : project.has_unread_chats
        ? ["bg-brand", t("newAnswers")]
        : project.last_active_at
          ? [
              "bg-muted-foreground/50",
              t("lastActive", { when: timeAgo(project.last_active_at, tTime, locale) }),
            ]
          : ["bg-muted-foreground/50", t("chatCount", { count: project.chat_count })];
  return (
    <span className={cn("flex min-w-0 items-center gap-2 text-sm", className)}>
      <span aria-hidden className={cn("size-2 shrink-0 rounded-full", dot)} />
      <span className="truncate">{text}</span>
    </span>
  );
}
