"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { ChevronRight, ExternalLink, ListChecks, Trash2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { AppTaskResults } from "@/components/app-tasks/app-task-results";
import { AppTaskStatusBadge } from "@/components/app-tasks/app-task-status";
import { AppTaskUnsaved } from "@/components/app-tasks/app-task-unsaved";
import { WorkflowRunStatusBadge } from "@/components/workflows/runs/run-status";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import {
  Badge,
  Button,
  ConfirmDialog,
  Input,
  Label,
  PAGE_SIZE,
  Pager,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Spinner,
} from "@/components/ui";
import { useAppTask, useAppTaskActions, useProjectTasks } from "@/hooks/use-app-tasks";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { cn, formatDateTime } from "@/lib/utils";
import { APP_TASK_STATUSES, type AppTaskStatus, type AppTaskSummary } from "@/types/app-task";
import type { Project } from "@/types/projects";

const ANY = "any";

interface Workflow {
  id: string;
  name: string;
}

function workflowsOf(tasks: AppTaskSummary[], chosen: Workflow | null): Workflow[] {
  const byId = new Map<string, string>();
  if (chosen !== null) byId.set(chosen.id, chosen.name);
  for (const task of tasks) {
    task.workflow_ids.forEach((id, index) => {
      if (!byId.has(id)) byId.set(id, task.workflow_names[index] ?? id);
    });
  }
  return [...byId].map(([id, name]) => ({ id, name }));
}

/**
 * The Project's Workflow runs, grouped into the App tasks they were submitted for
 * (#3712): who started each, how it went, what it was given and what it delivered.
 * Only work kept in this Project is listed - never a member's personal task.
 */
export function ProjectWorkflowRuns({ project }: { project: Project }) {
  const t = useTranslations("projects.runs");
  const tTasks = useTranslations("artifacts.tasks");
  const tErrors = useTranslations("errors");
  const [status, setStatus] = useState<AppTaskStatus | null>(null);
  const [workflow, setWorkflow] = useState<Workflow | null>(null);
  const [since, setSince] = useState<string | null>(null);
  const [until, setUntil] = useState<string | null>(null);
  const [page, setPage] = useState(0);
  const [expanded, setExpanded] = useState<string | null>(null);
  const filters = useMemo(
    () => ({
      statuses: status === null ? [] : [status],
      workflowId: workflow?.id ?? null,
      since,
      until,
      skip: page * PAGE_SIZE,
      limit: PAGE_SIZE,
    }),
    [status, workflow, since, until, page],
  );
  const { tasks, total, isLoading, error } = useProjectTasks(project.id, filters);
  const workflows = workflowsOf(tasks, workflow);
  const filtered = status !== null || workflow !== null || since !== null || until !== null;

  const refilter = (change: () => void) => {
    change();
    setPage(0);
    setExpanded(null);
  };

  // Four filters over "No workflow runs yet" narrowed nothing and pushed the one
  // sentence that mattered below a phone's fold.
  const nothingToFilter = !filtered && !isLoading && !error && total === 0;
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <div hidden={nothingToFilter} className="@container flex flex-wrap items-end gap-3">
        <div className="grid w-full max-w-[44rem] grid-cols-1 gap-3 @min-[21rem]:grid-cols-2 @min-[42rem]:grid-cols-4">
          <div className="min-w-0 space-y-1">
            <Label htmlFor="runs-status">{t("status")}</Label>
            <Select
              value={status ?? ANY}
              onValueChange={(value) =>
                refilter(() =>
                  setStatus(APP_TASK_STATUSES.find((entry) => entry === value) ?? null),
                )
              }
            >
              <SelectTrigger id="runs-status" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ANY}>{t("anyStatus")}</SelectItem>
                {APP_TASK_STATUSES.map((entry) => (
                  <SelectItem key={entry} value={entry}>
                    {tTasks(`status.${entry}`)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="min-w-0 space-y-1">
            <Label htmlFor="runs-workflow">{t("workflow")}</Label>
            <Select
              value={workflow?.id ?? ANY}
              onValueChange={(value) =>
                refilter(() => setWorkflow(workflows.find((entry) => entry.id === value) ?? null))
              }
            >
              <SelectTrigger id="runs-workflow" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ANY}>{t("anyWorkflow")}</SelectItem>
                {workflows.map((entry) => (
                  <SelectItem key={entry.id} value={entry.id}>
                    {entry.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="min-w-0 space-y-1">
            <Label htmlFor="runs-since">{t("since")}</Label>
            <Input
              id="runs-since"
              type="date"
              className="w-full min-w-0"
              value={since ?? ""}
              max={until ?? undefined}
              onChange={(event) => refilter(() => setSince(event.target.value || null))}
            />
          </div>
          <div className="min-w-0 space-y-1">
            <Label htmlFor="runs-until">{t("until")}</Label>
            <Input
              id="runs-until"
              type="date"
              className="w-full min-w-0"
              value={until ?? ""}
              min={since ?? undefined}
              onChange={(event) => refilter(() => setUntil(event.target.value || null))}
            />
          </div>
        </div>
        {filtered && (
          <Button
            variant="ghost"
            onClick={() =>
              refilter(() => {
                setStatus(null);
                setWorkflow(null);
                setSince(null);
                setUntil(null);
              })
            }
          >
            {t("clearFilters")}
          </Button>
        )}
      </div>
      {isLoading ? (
        <LoadingState variant="skeleton-list" rows={3} />
      ) : error ? (
        <ErrorState description={getErrorMessage(error, tErrors)} />
      ) : tasks.length === 0 ? (
        <EmptyState
          className="flex-1"
          icon={ListChecks}
          title={filtered ? t("noMatches") : t("empty")}
          description={filtered ? t("noMatchesHint") : t("emptyHint")}
        />
      ) : (
        <>
          <ul className="list-rows rounded-xl border p-1">
            {tasks.map((task) => (
              <TaskRow
                key={task.id}
                task={task}
                open={expanded === task.id}
                onToggle={() => setExpanded((now) => (now === task.id ? null : task.id))}
              />
            ))}
          </ul>
          <Pager
            page={page}
            pageCount={Math.max(1, Math.ceil(total / PAGE_SIZE))}
            matched={total}
            total={total}
            onPage={(next) => {
              setPage(next);
              setExpanded(null);
            }}
            counted={t("count", { count: total })}
          />
        </>
      )}
    </div>
  );
}

function TaskRow({
  task,
  open,
  onToggle,
}: {
  task: AppTaskSummary;
  open: boolean;
  onToggle: () => void;
}) {
  const t = useTranslations("projects.runs");
  const locale = useLocale();
  const panel = `task-${task.id}`;
  return (
    <li>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panel}
        onClick={onToggle}
        className="list-row flex w-full items-center gap-3 py-3 text-left"
      >
        <ChevronRight
          className={cn(
            "text-muted-foreground h-4 w-4 shrink-0 transition-transform motion-reduce:transition-none",
            open && "rotate-90",
          )}
          aria-hidden
        />
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium">{task.title}</span>
          <span className="text-muted-foreground block truncate text-xs">
            {t("rowFacts", {
              app: task.app_title,
              person: task.created_by_name ?? t("someone"),
              when: formatDateTime(task.last_activity_at, locale),
            })}
          </span>
        </span>
        <span className="text-muted-foreground hidden text-xs tabular-nums sm:inline">
          {t("runCount", { count: task.run_count })}
        </span>
        <AppTaskStatusBadge status={task.status} />
      </button>
      {open && (
        <div id={panel} className="border-t px-3 py-3 sm:pl-10">
          <TaskDetail taskId={task.id} />
        </div>
      )}
    </li>
  );
}

function TaskDetail({ taskId }: { taskId: string }) {
  const t = useTranslations("projects.runs");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const { task, isLoading, error } = useAppTask(taskId);
  const { remove } = useAppTaskActions();
  const [deleting, setDeleting] = useState(false);

  if (isLoading) return <Spinner />;
  if (error || task === null) {
    return <p className="text-destructive-ink text-sm">{getErrorMessage(error, tErrors)}</p>;
  }
  const inputs = task.inputs.filter((file) => file.superseded_in === null);
  const answers = Object.keys(task.state).length;

  return (
    <div className="space-y-4 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="outline" asChild>
          <Link href={`${ROUTES.ARTIFACT_DETAIL(task.artifact_id)}?task=${task.id}`}>
            <ExternalLink className="h-3.5 w-3.5" />
            {t("openInApp", { app: task.app_title })}
          </Link>
        </Button>
        {task.folder !== null && <Badge variant="outline">{task.folder}</Badge>}
        {task.can_delete && (
          <Button
            size="sm"
            variant="ghost"
            className="text-destructive ml-auto"
            onClick={() => setDeleting(true)}
          >
            <Trash2 className="h-3.5 w-3.5" />
            {t("delete")}
          </Button>
        )}
      </div>

      <section className="space-y-2">
        <h4 className="font-medium">{t("runs")}</h4>
        {task.runs.length === 0 ? (
          <p className="text-muted-foreground">{t("noRuns")}</p>
        ) : (
          <ul className="space-y-2">
            {[...task.runs].reverse().map((run) => (
              <li key={run.id} className="rounded-lg border px-3 py-1.5">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                  <span className="font-medium">{run.workflow_name ?? t("aWorkflow")}</span>
                  <WorkflowRunStatusBadge status={run.status} />
                  <span className="text-muted-foreground text-xs">
                    {t("runFacts", {
                      person: run.started_by_name ?? t("someone"),
                      when: formatDateTime(run.created_at, locale),
                    })}
                  </span>
                  {run.retry_of_run_id !== null && (
                    <span className="text-muted-foreground text-xs">{t("retry")}</span>
                  )}
                </div>
                {run.error_message && (
                  <p className="text-destructive-ink mt-1 text-xs break-words">
                    {run.error_message}
                  </p>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="space-y-2">
        <h4 className="font-medium">{t("inputs")}</h4>
        {inputs.length === 0 ? (
          <p className="text-muted-foreground">{t("noInputs")}</p>
        ) : (
          <ul className="text-muted-foreground list-inside list-disc">
            {inputs.map((file) => (
              <li key={file.id} className="truncate">
                {file.filename}
                {!file.available && ` - ${t("inputCleaned")}`}
              </li>
            ))}
          </ul>
        )}
        <p className="text-muted-foreground text-xs">{t("answers", { count: answers })}</p>
      </section>

      <section className="space-y-2">
        <h4 className="font-medium">{t("results")}</h4>
        <AppTaskUnsaved task={task} />
        <AppTaskResults files={task.deliverables} />
      </section>

      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title={t("deleteTitle", { task: task.title })}
        description={t("deleteWhy")}
        confirmLabel={t("delete")}
        destructive
        loading={remove.isPending}
        onConfirm={() =>
          remove.mutate(task, {
            onSuccess: () => setDeleting(false),
            onError: (failure) => toast.error(getErrorMessage(failure, tErrors)),
          })
        }
      />
    </div>
  );
}
