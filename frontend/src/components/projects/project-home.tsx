"use client";

import type { TaskBoard } from "@/lib/tasks-api";
import type { ReactNode } from "react";
import Link from "next/link";
import { Circle, FileText, House, Plus } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { ConversationAgents } from "@/components/agents/conversation-agents";
import { ArtifactCard } from "@/components/artifacts/artifact-card";
import { AgentFace } from "@/components/dashboard/agent-face";
import { ProjectProgress } from "@/components/projects/project-progress";
import { ErrorState, LoadingState } from "@/components/states";
import {
  ChatPicture,
  FilesPicture,
  StartTile,
  TasksPicture,
} from "@/components/projects/project-start";
import { Button, ListCardEmpty, Skeleton } from "@/components/ui";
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

type Section = "chats" | "tasks" | "files" | "apps";

/**
 * The project at a glance: what was made in it, what is left to do and what was
 * said last. A part with nothing in it is not a box saying so but the way to its
 * first item, after the parts that hold something.
 */
export function ProjectHome({
  project,
  onOpen,
}: {
  project: Project;
  onOpen: (section: Section) => void;
}) {
  const waiting = useHomeLoading(project.id);
  const held = useHeld(project);
  // Its parts are read apart, and each used to push the ones under it as it came.
  if (waiting) return <ProjectHomeLoading project={project} />;
  return (
    <div className="space-y-4 pb-2">
      <MadeHere project={project} />
      {(held.tasks || held.chats) && (
        <div className={cn("grid gap-4", held.tasks && held.chats && "lg:grid-cols-2")}>
          {held.tasks && <Tasks project={project} onOpen={() => onOpen("tasks")} />}
          {held.chats && <Chats project={project} onOpen={() => onOpen("chats")} />}
        </div>
      )}
      {held.files && <FileStrip project={project} onOpen={() => onOpen("files")} />}
      <FirstSteps project={project} held={held} onOpen={onOpen} />
    </div>
  );
}

/** Which parts have something to show; a part that could not be read shows its error. */
function useHeld(project: Project) {
  const { boards } = useDurableTasks();
  const { records } = useDurableTasks(projectBoard(boards.data, project.id)?.table_id);
  const chats = useProjectChats(project.id);
  const { files } = useProjectFiles(project.id);
  return {
    tasks:
      (project.task_count ?? 0) > 0 ||
      (records.data?.items.length ?? 0) > 0 ||
      Boolean(boards.error ?? records.error),
    chats: chats.total > 0 || Boolean(chats.error),
    files: files?.items.some((file) => !file.is_dir) ?? false,
  };
}

function FirstSteps({
  project,
  held,
  onOpen,
}: {
  project: Project;
  held: ReturnType<typeof useHeld>;
  onOpen: (section: Section) => void;
}) {
  const t = useTranslations("projects");
  const tTasks = useTranslations("durableTasks");
  if (!project.can_use) {
    return Object.values(held).some(Boolean) ? null : (
      <ListCardEmpty icon={House} title={t("noFilesYet")} description={t("noChatsViewer")} />
    );
  }
  if (held.tasks && held.chats && held.files) return null;
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
      {!held.chats && (
        <StartTile
          title={t("newChat")}
          picture={<ChatPicture />}
          href={ROUTES.PROJECT_CHAT(project.id)}
        />
      )}
      {!held.tasks && (
        <StartTile
          title={tTasks("newTask")}
          picture={<TasksPicture />}
          onClick={() => onOpen("tasks")}
        />
      )}
      {!held.files && (
        <StartTile
          title={t("addFile")}
          picture={<FilesPicture />}
          onClick={() => onOpen("files")}
        />
      )}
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
 * The parts the project's own counts promise, with as many rows as they count,
 * and the first steps where they promise none.
 */
export function ProjectHomeLoading({ project }: { project?: Project }) {
  const t = useTranslations("projects");
  const tTasks = useTranslations("durableTasks");
  const total = project?.task_count ?? 0;
  const chats = project ? (project.chat_count ?? 0) : ROWS_SHOWN;
  const tasks = !project || total > 0;
  return (
    <div role="status" aria-busy="true" aria-label={t("home")} className="space-y-4 pb-2">
      {(tasks || chats > 0) && (
        <div
          aria-hidden="true"
          inert
          className={cn("grid gap-4", tasks && chats > 0 && "lg:grid-cols-2")}
        >
          {tasks && (
            <PanelLoading
              title={tTasks("tasks")}
              rows={project ? total - (project.tasks_done ?? 0) : ROWS_SHOWN}
              progress={total > 0}
            />
          )}
          {chats > 0 && <PanelLoading title={t("chats")} rows={chats} />}
        </div>
      )}
      {(!tasks || chats === 0) && (
        <div aria-hidden="true" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {[!tasks, chats === 0].filter(Boolean).map((_, index) => (
            <Skeleton key={index} className="h-49 rounded-2xl" />
          ))}
        </div>
      )}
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
