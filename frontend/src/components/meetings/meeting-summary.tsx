"use client";

import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { Badge, Button, Card, CardContent, CardHeader, CardTitle } from "@/components/ui";
import { useMeetingActions } from "@/hooks/use-meetings";
import { getErrorMessage } from "@/lib/api-error";
import type { MeetingDetail, Summary, TaskCandidate } from "@/lib/meetings-api";
import { formatDate } from "@/lib/utils";

/** The summary read, its decisions, and its action items to add to a task board. */
export function MeetingSummary({
  meeting,
  summary,
  live,
}: {
  meeting: MeetingDetail;
  summary: Summary | undefined;
  live: boolean;
}) {
  const t = useTranslations("meetings.summary");
  const tErrors = useTranslations("errors");
  const { add, dismiss } = useMeetingActions(meeting);
  const proposed = summary?.tasks.filter((task) => task.state === "proposed") ?? [];
  const clear = proposed.filter((task) => task.clear).map((task) => task.id);
  const addTasks = async (ids: string[]) => {
    try {
      await add.mutateAsync(ids);
      toast.success(t("tasksAdded", { count: ids.length }));
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between gap-3">
        <CardTitle>{t("title")}</CardTitle>
        {meeting.owned && clear.length > 0 && (
          <Button size="sm" onClick={() => void addTasks(clear)} disabled={add.isPending}>
            {t("addClear")}
          </Button>
        )}
      </CardHeader>
      <CardContent className="space-y-5">
        {!summary ? (
          <p className="text-muted-foreground text-sm">
            {live ? t("pendingLive") : meeting.processing ? t("writing") : t("none")}
          </p>
        ) : summary.status === "failed" ? (
          <p className="text-destructive-ink text-sm">{summary.error ?? t("failed")}</p>
        ) : summary.status !== "ready" ? (
          <p className="text-muted-foreground text-sm">{t("writing")}</p>
        ) : (
          <>
            <p className="text-sm whitespace-pre-wrap">{summary.body}</p>
            {summary.decisions.length > 0 && (
              <section className="space-y-2">
                <h3 className="text-sm font-medium">{t("decisions")}</h3>
                <ul className="list-disc space-y-1 pl-5 text-sm">
                  {summary.decisions.map((decision) => (
                    <li key={decision}>{decision}</li>
                  ))}
                </ul>
              </section>
            )}
            {summary.tasks.length > 0 && (
              <section className="space-y-2">
                <h3 className="text-sm font-medium">{t("tasks")}</h3>
                <ul className="divide-border divide-y rounded-lg border">
                  {summary.tasks.map((task) => (
                    <TaskRow
                      key={task.id}
                      task={task}
                      owned={meeting.owned}
                      busy={add.isPending || dismiss.isPending}
                      onAdd={() => void addTasks([task.id])}
                      onDismiss={() => dismiss.mutate(task.id)}
                    />
                  ))}
                </ul>
              </section>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}

function TaskRow({
  task,
  owned,
  busy,
  onAdd,
  onDismiss,
}: {
  task: TaskCandidate;
  owned: boolean;
  busy: boolean;
  onAdd: () => void;
  onDismiss: () => void;
}) {
  const t = useTranslations("meetings.summary");
  const locale = useLocale();
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium">{task.title}</p>
        <p className="text-muted-foreground text-xs">
          {[task.assignee_name, task.due_at && t("due", { date: formatDate(task.due_at, locale) })]
            .filter(Boolean)
            .join(" · ")}
        </p>
      </div>
      {task.state === "proposed" && owned ? (
        <>
          <Button size="sm" variant="ghost" onClick={onDismiss} disabled={busy}>
            {t("dismiss")}
          </Button>
          <Button size="sm" variant="outline" onClick={onAdd} disabled={busy}>
            {t("addTask")}
          </Button>
        </>
      ) : (
        task.state !== "proposed" && <Badge variant="secondary">{t(`state.${task.state}`)}</Badge>
      )}
    </li>
  );
}
