"use client";

import { useState } from "react";
import Link from "next/link";
import {
  Check,
  ChevronsUpDown,
  ClipboardList,
  Eye,
  FileStack,
  FolderOpen,
  Lock,
  Plus,
  TriangleAlert,
} from "lucide-react";
import { useTranslations } from "next-intl";

import { AppTaskResults } from "@/components/app-tasks/app-task-results";
import { AppTaskStatusBadge } from "@/components/app-tasks/app-task-status";
import { AppTaskUnsaved } from "@/components/app-tasks/app-task-unsaved";
import { NewAppTaskDialog } from "@/components/app-tasks/new-app-task-dialog";
import { Badge, Button, Input, Popover, PopoverContent, PopoverTrigger } from "@/components/ui";
import type { OpenTask } from "@/hooks/use-artifact-actions";
import { useAppTasks } from "@/hooks/use-app-tasks";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import type { AppTask, AppTaskStatus } from "@/types/app-task";

interface Props {
  artifactId: string;
  appTitle: string;
  taskId: string | null;
  open: OpenTask | null;
  /** The task named in the address could not be read: deleted, or not the reader's. */
  missing: boolean;
  onSelect: (taskId: string | null) => void;
}

/**
 * The App task the page works in (#3712), above the page: which one, where its
 * files are kept, how it stands and what it delivered. The task is in the address
 * (`?task=`), so a refresh or a link from the Project opens the same one.
 */
export function AppTaskBar({ artifactId, appTitle, taskId, open, missing, onSelect }: Props) {
  const t = useTranslations("artifacts.tasks");
  const [creating, setCreating] = useState(false);
  const task = open?.task ?? null;

  return (
    <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1.5 border-b px-3 py-2 text-sm">
      <ClipboardList className="text-muted-foreground h-4 w-4 shrink-0" aria-hidden />
      <TaskPicker
        artifactId={artifactId}
        taskId={taskId}
        label={missing ? t("unavailable") : (task?.title ?? t("none"))}
        onSelect={onSelect}
      />
      {missing ? (
        <span className="text-muted-foreground">{t("unavailableWhy")}</span>
      ) : task !== null ? (
        <TaskFacts open={open} task={task} />
      ) : (
        <span className="text-muted-foreground hidden sm:inline">{t("noneWhy")}</span>
      )}
      <span className="ml-auto flex items-center gap-2">
        {task !== null && <ResultsButton task={task} />}
        <Button size="sm" variant="outline" onClick={() => setCreating(true)}>
          <Plus className="h-3.5 w-3.5" />
          {t("new")}
        </Button>
      </span>
      <NewAppTaskDialog
        open={creating}
        onOpenChange={setCreating}
        artifactId={artifactId}
        appTitle={appTitle}
        onCreated={(created) => onSelect(created.id)}
      />
    </div>
  );
}

/**
 * Which task to work in: the most recently active ones, and any other found by its
 * name. An App can hold more tasks than a list can show, so the rest are a search
 * away, and the picker says how many it is not showing.
 */
function TaskPicker({
  artifactId,
  taskId,
  label,
  onSelect,
}: {
  artifactId: string;
  taskId: string | null;
  label: string;
  onSelect: (taskId: string | null) => void;
}) {
  const t = useTranslations("artifacts.tasks");
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const { tasks, total, isLoading } = useAppTasks(artifactId, search, open);
  const searching = search.trim() !== "";

  const choose = (id: string | null) => {
    setOpen(false);
    setSearch("");
    onSelect(id);
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          size="sm"
          variant="outline"
          className="h-8 max-w-72 min-w-44 justify-between font-normal"
          aria-label={t("choose")}
        >
          <span className="truncate">{label}</span>
          <ChevronsUpDown className="text-muted-foreground h-3.5 w-3.5 shrink-0" aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-80 space-y-2 p-2">
        <Input
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder={t("findTask")}
          aria-label={t("findTask")}
          className="h-8"
        />
        <div className="max-h-64 space-y-0.5 overflow-y-auto">
          {!searching && (
            <TaskOption selected={taskId === null} onClick={() => choose(null)}>
              {t("none")}
            </TaskOption>
          )}
          {isLoading ? (
            <p className="text-muted-foreground px-2 py-1.5">{t("findingTasks")}</p>
          ) : searching && tasks.length === 0 ? (
            <p className="text-muted-foreground px-2 py-1.5">{t("noTasksFound")}</p>
          ) : (
            tasks.map((item) => (
              <TaskOption
                key={item.id}
                selected={item.id === taskId}
                onClick={() => choose(item.id)}
                status={item.status}
              >
                {item.title}
              </TaskOption>
            ))
          )}
        </div>
        {total > tasks.length && (
          <p className="text-muted-foreground px-2 text-xs">
            {t("moreTasks", { count: total - tasks.length })}
          </p>
        )}
      </PopoverContent>
    </Popover>
  );
}

function TaskOption({
  selected,
  onClick,
  status,
  children,
}: {
  selected: boolean;
  onClick: () => void;
  /** How the task stands; none for "No task". */
  status?: AppTaskStatus;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={selected ? "true" : undefined}
      className={cn(
        "hover:bg-accent flex w-full items-center gap-2 rounded-sm px-2 py-1.5 text-left",
        selected && "font-medium",
      )}
    >
      <Check className={cn("h-3.5 w-3.5 shrink-0", !selected && "invisible")} aria-hidden />
      <span className="min-w-0 flex-1 truncate">{children}</span>
      {status !== undefined && <AppTaskStatusBadge status={status} />}
    </button>
  );
}

function TaskFacts({ open, task }: { open: OpenTask | null; task: AppTask }) {
  const t = useTranslations("artifacts.tasks");
  return (
    <>
      <AppTaskStatusBadge status={task.status} />
      {task.project_id !== null && task.folder !== null ? (
        <Link
          href={`${ROUTES.PROJECT_DETAIL(task.project_id)}?tab=runs`}
          className="text-muted-foreground hover:text-foreground flex min-w-0 items-center gap-1.5"
        >
          <FolderOpen className="h-3.5 w-3.5 shrink-0" aria-hidden />
          <span className="truncate">
            {t("keptIn", { project: open?.projectName ?? t("aProject"), folder: task.folder })}
          </span>
        </Link>
      ) : (
        <span className="text-muted-foreground flex items-center gap-1.5">
          <Lock className="h-3.5 w-3.5 shrink-0" aria-hidden />
          {t("personalShort")}
        </span>
      )}
      {!task.can_continue && (
        <Badge variant="outline">
          <Eye className="h-3 w-3" aria-hidden />
          {t("readOnly")}
        </Badge>
      )}
    </>
  );
}

function ResultsButton({ task }: { task: AppTask }) {
  const t = useTranslations("artifacts.tasks");
  const unsaved = task.runs.some((run) => run.delivery === "failed");
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button size="sm" variant="ghost">
          {unsaved ? (
            <TriangleAlert className="text-destructive h-3.5 w-3.5" aria-hidden />
          ) : (
            <FileStack className="h-3.5 w-3.5" />
          )}
          {t("results", { count: task.deliverables.length })}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[min(26rem,calc(100vw-2rem))] space-y-3">
        <p className="text-sm font-medium">{t("resultsTitle")}</p>
        <AppTaskUnsaved task={task} />
        <AppTaskResults files={task.deliverables} />
      </PopoverContent>
    </Popover>
  );
}
