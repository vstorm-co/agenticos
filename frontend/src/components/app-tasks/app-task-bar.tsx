"use client";

import { useState } from "react";
import Link from "next/link";
import { ClipboardList, Eye, FileStack, FolderOpen, Lock, Plus } from "lucide-react";
import { useTranslations } from "next-intl";

import { AppTaskResults } from "@/components/app-tasks/app-task-results";
import { AppTaskStatusBadge } from "@/components/app-tasks/app-task-status";
import { NewAppTaskDialog } from "@/components/app-tasks/new-app-task-dialog";
import {
  Badge,
  Button,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Select,
  SelectContent,
  SelectItem,
  SelectSeparator,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import type { OpenTask } from "@/hooks/use-artifact-actions";
import { useAppTasks } from "@/hooks/use-app-tasks";
import { ROUTES } from "@/lib/constants";
import type { AppTask } from "@/types/app-task";

/** The select's value for working in no task. */
const NONE = "none";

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
  const { tasks } = useAppTasks(artifactId);
  const [creating, setCreating] = useState(false);
  const task = open?.task ?? null;
  // The open task is listed even before the list has it, so the select can name it.
  const listed =
    task !== null && !tasks.some((item) => item.id === task.id) ? [task, ...tasks] : tasks;

  return (
    <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1.5 border-b px-3 py-2 text-sm">
      <ClipboardList className="text-muted-foreground h-4 w-4 shrink-0" aria-hidden />
      <Select
        value={taskId ?? NONE}
        onValueChange={(value) => onSelect(value === NONE ? null : value)}
      >
        <SelectTrigger className="h-8 w-auto max-w-72 min-w-44" aria-label={t("choose")}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={NONE}>{t("none")}</SelectItem>
          {listed.length > 0 && <SelectSeparator />}
          {listed.map((item) => (
            <SelectItem key={item.id} value={item.id}>
              {item.title}
            </SelectItem>
          ))}
          {missing && taskId !== null && (
            <SelectItem value={taskId} disabled>
              {t("unavailable")}
            </SelectItem>
          )}
        </SelectContent>
      </Select>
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
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button size="sm" variant="ghost">
          <FileStack className="h-3.5 w-3.5" />
          {t("results", { count: task.deliverables.length })}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[min(26rem,calc(100vw-2rem))] space-y-3">
        <p className="text-sm font-medium">{t("resultsTitle")}</p>
        <AppTaskResults files={task.deliverables} />
      </PopoverContent>
    </Popover>
  );
}
