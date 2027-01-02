"use client";

import type { TaskBoard } from "@/lib/tasks-api";
import type { ReactNode } from "react";
import Link from "next/link";
import { Circle, FileText, Plus } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { ConversationAgents } from "@/components/agents/conversation-agents";
import { ArtifactCard } from "@/components/artifacts/artifact-card";
import { AgentFace } from "@/components/dashboard/agent-face";
import { ProjectProgress } from "@/components/projects/project-progress";
import { ErrorState, LoadingState } from "@/components/states";
import { Button, Skeleton } from "@/components/ui";
import { useArtifacts } from "@/hooks/use-artifacts";
import { useDurableTasks } from "@/hooks/use-durable-tasks";
import { useProjectChats, useProjectFiles } from "@/hooks/use-projects";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import type { DurableTask } from "@/lib/tasks-api";
import { cn, timeAgo } from "@/lib/utils";
import type { ProjectChat } from "@/types";
import type { Project } from "@/types/projects";

const APPS_SHOWN = 3;
const ROWS_SHOWN = 5;
const FILES_SHOWN = 4;
/** How many rows a part draws while it has none of its own. */
const GHOST_ROWS = 3;

type Section = "chats" | "tasks" | "files" | "apps";

/**
 * The project at a glance: what was made in it, what is left to do and what was
 * said last. A new project has the same parts in the same places: each shows the
 * shape of what will stand there and the way to its first item.
 */
export function ProjectHome({
  project,
  onOpen,
}: {
  project: Project;
  onOpen: (section: Section) => void;
}) {
  const waiting = useHomeLoading(project.id);
  // Its parts are read apart, and each used to push the ones under it as it came.
  if (waiting) return <ProjectHomeLoading project={project} />;
  return (
    <div className="space-y-4 pb-2">
      <MadeHere project={project} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Tasks project={project} onOpen={() => onOpen("tasks")} />
        <Chats project={project} onOpen={() => onOpen("chats")} />
      </div>
      <FileStrip project={project} onOpen={() => onOpen("files")} />
    </div>
  );
}

function useHomeLoading(projectId: string): boolean {
  const apps = useArtifacts({ projectId, skip: 0, limit: APPS_SHOWN });
  const chats = useProjectChats(projectId);
  const files = useProjectFiles(projectId);
  const { boards } = useDurableTasks();
  const { records } = useDurableTasks(projectBoard(boards.data, projectId)?.table_id);
  return (
    apps.isLoading ||
    chats.isLoading ||
    files.isLoading ||
    boards.isLoading ||
    (boards.data !== undefined && records.isLoading)
  );
}

const projectBoard = (boards: TaskBoard[] | undefined, projectId: string) =>
  boards?.find((entry) => entry.scope_kind === "project" && entry.scope_id === projectId);

/**
 * The project's parts in their places, with as many rows as its own counts promise.
 */
export function ProjectHomeLoading({ project }: { project?: Project }) {
  const t = useTranslations("projects");
  const tTasks = useTranslations("durableTasks");
  const total = project?.task_count ?? 0;
  return (
    <div role="status" aria-busy="true" aria-label={t("home")} className="space-y-4 pb-2">
      <div aria-hidden="true" inert className="grid gap-4 lg:grid-cols-2">
        <PanelLoading
          title={tTasks("tasks")}
          rows={total === 0 ? GHOST_ROWS : total - (project?.tasks_done ?? 0)}
          progress={total > 0}
        />
        <PanelLoading title={t("chats")} rows={project?.chat_count || GHOST_ROWS} />
      </div>
      <Skeleton className="h-17 rounded-2xl" />
    </div>
  );
}

function PanelLoading({
  title,
  rows,
  progress = false,
}: {
  title: string;
  rows: number;
  progress?: boolean;
}) {
  return (
    <div className="bg-card min-w-0 rounded-2xl border p-5">
      <div className="flex min-h-9 items-center">
        <h2 className="text-sm font-semibold">{title}</h2>
        <Skeleton className="ms-auto h-4 w-20" />
      </div>
      {progress && <Skeleton className="mt-2 mb-1 h-1 w-full rounded-full" />}
      {rows > 0 ? (
        <LoadingState rows={Math.min(rows, ROWS_SHOWN)} />
      ) : (
        <div className="py-6">
          <Skeleton className="h-5 w-40" />
        </div>
      )}
    </div>
  );
}

/** The rows a part will hold, in outline, under the way to its first one. */
function FirstRow({ note, children }: { note: string; children: ReactNode }) {
  return (
    <div className="relative">
      <ul
        aria-hidden
        className="[mask-image:linear-gradient(to_bottom,black,transparent)] opacity-60"
      >
        {["w-3/5", "w-2/5", "w-1/2"].map((width) => (
          <li key={width} className="flex min-h-14 items-center gap-3 border-b last:border-b-0">
            <span className="bg-muted size-7 shrink-0 rounded-full" />
            <span className="flex-1 space-y-2">
              <span className={cn("bg-muted block h-2 rounded-full", width)} />
              <span className="bg-muted block h-2 w-1/4 rounded-full" />
            </span>
          </li>
        ))}
      </ul>
      <div className="absolute inset-0 grid place-content-center justify-items-center gap-3 text-center">
        {children || <p className="text-muted-foreground text-sm">{note}</p>}
      </div>
    </div>
  );
}

function MadeHere({ project }: { project: Project }) {
  const t = useTranslations("projects");
  const { artifacts } = useArtifacts({ projectId: project.id, skip: 0, limit: APPS_SHOWN });
  if (artifacts.length === 0) return null;
  return (
    <ul aria-label={t("apps")} className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
      {artifacts.map((artifact) => (
        <li key={artifact.id} className="grid min-w-0">
          <ArtifactCard artifact={artifact} />
        </li>
      ))}
    </ul>
  );
}

function Panel({
  title,
  detail,
  action,
  onOpen,
  children,
}: {
  title: string;
  detail?: ReactNode;
  action: string;
  onOpen: () => void;
  children: ReactNode;
}) {
  return (
    <section aria-label={title} className="bg-card min-w-0 rounded-2xl border p-5">
      <div className="flex min-h-9 items-center gap-2">
        <h2 className="text-sm font-semibold">{title}</h2>
        {detail && <span className="text-muted-foreground text-sm tabular-nums">{detail}</span>}
        <Button variant="ghost" size="sm" className="ms-auto -me-2" onClick={onOpen}>
          {action}
        </Button>
      </div>
      {children}
    </section>
  );
}

function Tasks({ project, onOpen }: { project: Project; onOpen: () => void }) {
  const t = useTranslations("projects");
  const tTasks = useTranslations("durableTasks");
  const tErrors = useTranslations("errors");
  const { boards } = useDurableTasks();
  const board = projectBoard(boards.data, project.id);
  const { records } = useDurableTasks(board?.table_id);
  const open = records.data?.items
    .filter((task) => task.status !== "done" && task.status !== "cancelled")
    .slice(0, ROWS_SHOWN);
  const total = project.task_count ?? 0;
  const error = boards.error ?? records.error;
  return (
    <Panel
      title={tTasks("tasks")}
      detail={total > 0 && t("tasksDone", { done: project.tasks_done ?? 0, total })}
      action={t("openBoard")}
      onOpen={onOpen}
    >
      <ProjectProgress project={project} said={false} className="mt-2 mb-1" />
      {error ? (
        <ErrorState description={getErrorMessage(error, tErrors)} />
      ) : total === 0 && !records.data?.items.length ? (
        <FirstRow note={t("noTasksYet")}>
          {project.can_use && (
            <Button onClick={onOpen}>
              <Plus aria-hidden />
              {tTasks("newTask")}
            </Button>
          )}
        </FirstRow>
      ) : !open?.length ? (
        <p className="text-muted-foreground py-6 text-sm">{t("allTasksDone")}</p>
      ) : (
        <ul>
          {open.map((task) => (
            <li key={task.id} className="border-b last:border-b-0">
              <TaskRow task={task} />
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

const ROW =
  "hover:bg-accent/50 focus-visible:ring-ring -mx-2 flex min-h-14 items-center gap-3 rounded-lg px-2 py-2.5 outline-none focus-visible:ring-2";

function TaskRow({ task }: { task: DurableTask }) {
  const t = useTranslations("durableTasks");
  const locale = useLocale();
  const due =
    task.due_at &&
    new Intl.DateTimeFormat(locale, { day: "numeric", month: "short" }).format(
      new Date(task.due_at),
    );
  return (
    <Link href={ROUTES.TABLE_RECORD(task.table_id, task.id)} className={ROW}>
      {task.assignee_agent_id ? (
        <AgentFace agentId={task.assignee_agent_id} className="size-7 shrink-0" />
      ) : (
        <span className="grid size-7 shrink-0 place-items-center">
          <Circle className="text-muted-foreground size-4" aria-hidden />
        </span>
      )}
      <span className="min-w-0">
        <span className="block truncate text-sm font-medium">{task.title}</span>
        <span className="text-muted-foreground block truncate text-xs">
          {[t(`status.${task.status}`), due].filter(Boolean).join(" · ")}
        </span>
      </span>
    </Link>
  );
}

function Chats({ project, onOpen }: { project: Project; onOpen: () => void }) {
  const t = useTranslations("projects");
  const tErrors = useTranslations("errors");
  const { chats, total, error } = useProjectChats(project.id);
  return (
    <Panel title={t("chats")} detail={total || null} action={t("allChats")} onOpen={onOpen}>
      {error ? (
        <ErrorState description={getErrorMessage(error, tErrors)} />
      ) : total === 0 ? (
        <FirstRow note={t("noChatsYet")}>
          {project.can_use && (
            <Button asChild>
              <Link href={ROUTES.PROJECT_CHAT(project.id)}>
                <Plus aria-hidden />
                {t("newChat")}
              </Link>
            </Button>
          )}
        </FirstRow>
      ) : (
        <ul>
          {chats.slice(0, ROWS_SHOWN).map((chat) => (
            <li key={chat.id} className="border-b last:border-b-0">
              <ChatRow chat={chat} />
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

function ChatRow({ chat }: { chat: ProjectChat }) {
  const t = useTranslations("projects");
  const tChat = useTranslations("chat");
  const tTime = useTranslations("time");
  const locale = useLocale();
  return (
    <Link href={`${ROUTES.CHAT}?id=${chat.id}`} className={ROW}>
      <ConversationAgents
        agents={chat.agents ?? []}
        codingAgents={chat.coding_agents}
        size="row"
        showName={false}
      />
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-medium">
          {chat.title || t("untitledChat")}
        </span>
        <span className="text-muted-foreground block truncate text-xs">
          {chat.working ? t("isWorking", { name: chat.working.name }) : chat.owner?.name}
        </span>
      </span>
      {chat.unread === true && (
        <span
          role="status"
          aria-label={tChat("sidebar.unread")}
          className="unread-dot relative size-2 shrink-0 rounded-full"
        />
      )}
      <span className="text-muted-foreground shrink-0 text-xs">
        {timeAgo(chat.updated_at ?? chat.created_at, tTime, locale)}
      </span>
    </Link>
  );
}

/** The files every chat here reads, named; the Files tab holds the tree and its uploads. */
function FileStrip({ project, onOpen }: { project: Project; onOpen: () => void }) {
  const t = useTranslations("projects");
  const { files } = useProjectFiles(project.id);
  const items = files?.items.filter((file) => !file.is_dir) ?? [];
  return (
    <section
      aria-label={t("files")}
      className="bg-card flex flex-wrap items-center gap-2 rounded-2xl border p-4"
    >
      <FileText className="text-muted-foreground size-5 shrink-0" aria-hidden />
      <h2 className="me-1 text-sm font-semibold">{t("fileCount", { count: items.length })}</h2>
      {items.slice(0, FILES_SHOWN).map((file) => (
        <span
          key={file.path}
          title={file.path}
          className="bg-muted max-w-56 truncate rounded-lg px-2.5 py-1 text-xs max-md:hidden"
        >
          {file.path.split("/").pop()}
        </span>
      ))}
      <Button variant="secondary" size="sm" className="ms-auto" onClick={onOpen}>
        {project.can_use && <Plus className="size-4" aria-hidden />}
        {project.can_use ? t("addFile") : t("openFiles")}
      </Button>
    </section>
  );
}
