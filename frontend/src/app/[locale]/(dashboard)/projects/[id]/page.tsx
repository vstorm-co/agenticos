"use client";

import { ProjectAvatar, splitLeadingEmoji } from "@/components/projects/project-avatar";

import { use, useId, useState } from "react";
import Link from "next/link";
import { ExportResourceDialog } from "@/components/portability/resource-export-dialog";
import {
  Download,
  Plus,
  AppWindow,
  House,
  Layers,
  ListChecks,
  ListTodo,
  Settings,
} from "lucide-react";
import { DocumentIcon as Files, ChatIcon as MessageSquare } from "@/components/icons/product-icons";
import { useTranslations } from "next-intl";

import { PageHeader } from "@/components/dashboard/page-header";
import { ProjectTrackingControl } from "@/components/projects/project-tracking-control";
import { ProjectResources } from "@/components/projects/project-resources";
import { ProjectHome } from "@/components/projects/project-home";
import { ProjectApps } from "@/components/projects/project-apps";
import { ProjectChats } from "@/components/projects/project-chats";
import { ProjectWorkflowRuns } from "@/components/projects/project-workflow-runs";
import { FileExplorer } from "@/components/sandboxes/workspace-explorer";
import { Skeleton } from "@/components/ui/skeleton";
import { ProjectFiles } from "@/components/projects/project-files";
import { ProjectTasks } from "@/components/projects/project-tasks";
import { ProjectSettings } from "@/components/projects/project-settings";
import { ShareResourceButton } from "@/components/sharing/share-resource-button";
import { useAudienceAccess } from "@/components/sharing/audience-chip";
import { ErrorState, LoadingState } from "@/components/states";
import { ResourceUnavailable } from "@/components/states/resource-unavailable";
import { Button, Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui";
import { useUrlState } from "@/hooks";
import { useProject, useProjectChatCount } from "@/hooks/use-projects";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";

const TABS = ["home", "chats", "tasks", "files", "apps", "resources", "runs", "settings"] as const;
type Tab = (typeof TABS)[number];

/**
 * One project: its chats, its tasks, the files every agent in it shares, and the
 * instructions they all read. The tab is in the address, so "look at the files
 * in Launch" is a link.
 */
export default function ProjectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const tp = useTranslations("portability");
  const [exportOpen, setExportOpen] = useState(false);
  const chatCountId = useId();
  const t = useTranslations("projects");
  const tErrors = useTranslations("errors");
  const tNav = useTranslations("nav");
  const tTasks = useTranslations("durableTasks");
  const { project, isLoading, error } = useProject(id);
  const access = useAudienceAccess(project?.visibility, project?.shared_groups);
  const chatCount = useProjectChatCount(id) ?? project?.chat_count;
  // "Chats 0" over "No chats yet" said it twice.
  const chatsCounted = project !== undefined && (chatCount ?? 0) > 0;
  const [tabParam, setTabParam] = useUrlState("tab");
  const tab: Tab = TABS.find((entry) => entry === tabParam) ?? "home";
  // The Files tab unmounts while another tab is open.
  const folders = useState<Set<string> | null>(null);
  // The Tasks tab puts its board's New task here, in place of New chat.
  const [taskActions, setTaskActions] = useState<HTMLElement | null>(null);

  const show = (value: string) =>
    useUnsavedChangesStore
      .getState()
      .leave(() => setTabParam(value === "home" ? null : value), [`project-settings:${id}`]);

  // A missing or private project is a way back to the list, not "Something went
  // wrong" with nowhere to go.
  if (error instanceof ApiError && (error.status === 404 || error.status === 403)) {
    return <ResourceUnavailable back={ROUTES.PROJECTS} label={tNav("allProjects")} />;
  }
  if (error || (project === null && !isLoading)) {
    return <ErrorState description={getErrorMessage(error, tErrors)} />;
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-hidden pb-4 sm:gap-4">
      {exportOpen && project?.can_edit && (
        <ExportResourceDialog
          open={exportOpen}
          onOpenChange={setExportOpen}
          rootKind="project"
          resourceId={project.id}
        />
      )}
      <PageHeader
        className="mb-0 shrink-0 md:mb-0"
        breadcrumbs={[
          { label: t("title"), href: ROUTES.PROJECTS },
          // Not the list's name again while the project loads: "Projects >
          // Projects" read as a page about the list.
          { label: project?.name ?? "" },
        ]}
        icon={
          project ? (
            <ProjectAvatar name={project.name} size="lg" />
          ) : (
            <Skeleton className="size-10 rounded-xl" />
          )
        }
        access={access}
        title={
          (project && splitLeadingEmoji(project.name).rest) ?? (
            <span aria-hidden className="bg-muted inline-block h-7 w-48 animate-pulse rounded-md" />
          )
        }
        description={project?.description ?? undefined}
        secondaryActions={
          project && (
            <>
              {/* Beside Share rather than New chat: on a phone it is a row of
                  the "…" menu, and New chat is the header's one button. */}
              {/* Its tracker keeps the task board, so it stands with the board. */}
              {tab === "tasks" &&
                project.can_use &&
                !["queued", "running"].includes(project.workspace_move?.status ?? "") && (
                  <ProjectTrackingControl project={project} />
                )}
              <ShareResourceButton
                resourceType="project"
                resourceId={project.id}
                name={project.name}
                canManage={project.can_edit}
              />
            </>
          )
        }
        menu={[
          project?.can_edit && {
            kind: "item",
            label: tp("exportProjectTitle"),
            icon: Download,
            onSelect: () => setExportOpen(true),
          },
        ]}
        actions={
          project ? (
            tab === "tasks" ? (
              <span ref={setTaskActions} className="contents" />
            ) : (
              <>
                {project.can_use &&
                  !["queued", "running"].includes(project.workspace_move?.status ?? "") && (
                    <Button asChild>
                      <Link
                        data-phone-create
                        href={ROUTES.PROJECT_CHAT(project.id)}
                        data-tour="project-new-chat"
                      >
                        <Plus className="h-4 w-4" />
                        <span className="max-md:sr-only">{t("newChat")}</span>
                      </Link>
                    </Button>
                  )}
              </>
            )
          ) : (
            <Skeleton className="h-9 w-28" />
          )
        }
      />

      <Tabs
        value={tab}
        onValueChange={(value) => {
          if (value !== tab) show(value);
        }}
        className="flex min-h-0 flex-1 flex-col"
      >
        {/* Seven tabs and their icons ran past a phone's edge; the names alone
            fit more of them before the strip scrolls. */}
        <TabsList data-tour="project-tabs" className="shrink-0 max-sm:[&_svg]:hidden">
          <TabsTrigger disabled={isLoading} value="home">
            <House className="size-4 shrink-0" aria-hidden />
            {t("home")}
          </TabsTrigger>
          <TabsTrigger
            disabled={isLoading}
            value="chats"
            aria-label={t("chats")}
            aria-describedby={chatsCounted ? chatCountId : undefined}
          >
            <MessageSquare className="size-4 shrink-0" aria-hidden />
            {t("chats")}
            {chatsCounted && (
              <>
                <span
                  className="bg-muted text-muted-foreground rounded-md px-1.5 py-0.5 text-xs tabular-nums"
                  aria-hidden
                >
                  {chatCount}
                </span>
                <span id={chatCountId} className="sr-only">
                  {t("chatCount", { count: chatCount ?? 0 })}
                </span>
              </>
            )}
          </TabsTrigger>
          <TabsTrigger disabled={isLoading} value="tasks" data-tour="project-tab-tasks">
            <ListTodo className="size-4 shrink-0" aria-hidden />
            {tTasks("tasks")}
          </TabsTrigger>
          <TabsTrigger disabled={isLoading} value="files">
            <Files className="size-4 shrink-0" aria-hidden />
            {t("files")}
          </TabsTrigger>
          <TabsTrigger disabled={isLoading} value="apps">
            <AppWindow className="size-4 shrink-0" aria-hidden />
            {t("apps")}
          </TabsTrigger>
          <TabsTrigger disabled={isLoading} value="resources" data-tour="project-tab-resources">
            <Layers className="size-4 shrink-0" aria-hidden />
            {t("resources.title")}
          </TabsTrigger>
          <TabsTrigger disabled={isLoading} value="runs">
            <ListChecks className="size-4 shrink-0" aria-hidden />
            {t("runs.title")}
          </TabsTrigger>
          <TabsTrigger disabled={isLoading} value="settings">
            <Settings className="size-4 shrink-0" aria-hidden />
            {tNav("settings")}
          </TabsTrigger>
        </TabsList>
        <TabsContent value="home" className="min-h-0 flex-1 overflow-auto">
          {project ? (
            <ProjectHome project={project} onOpen={show} />
          ) : (
            <LoadingState variant="skeleton-cards" />
          )}
        </TabsContent>
        <TabsContent value="tasks" className="flex min-h-0 flex-1 flex-col overflow-hidden">
          {project ? (
            <ProjectTasks project={project} actionsSlot={taskActions} />
          ) : (
            <LoadingState variant="skeleton-board" />
          )}
        </TabsContent>
        <TabsContent value="resources" className="flex min-h-0 flex-1 flex-col overflow-hidden">
          {project && <ProjectResources project={project} />}
        </TabsContent>
        <TabsContent value="files" className="flex min-h-0 flex-1 flex-col overflow-hidden">
          {project ? (
            <ProjectFiles project={project} folders={folders} />
          ) : (
            <FileExplorer source={{ kind: "project", id }} files={null} isLoading error={null} />
          )}
        </TabsContent>
        <TabsContent value="chats" className="flex min-h-0 flex-1 flex-col overflow-auto">
          {project ? (
            <ProjectChats project={project} />
          ) : (
            <LoadingState variant="skeleton-list" rows={3} />
          )}
        </TabsContent>
        <TabsContent value="apps" className="flex min-h-0 flex-1 flex-col overflow-auto">
          {project ? (
            <ProjectApps project={project} />
          ) : (
            <LoadingState
              variant="skeleton-cards"
              className="grid-cols-1 sm:grid-cols-1 md:grid-cols-2"
            />
          )}
        </TabsContent>
        <TabsContent value="runs" className="flex min-h-0 flex-1 flex-col overflow-auto">
          {project ? (
            <ProjectWorkflowRuns project={project} />
          ) : (
            <LoadingState variant="skeleton-list" rows={3} />
          )}
        </TabsContent>
        <TabsContent value="settings" className="min-h-0 flex-1 overflow-auto">
          {/* Keyed on the saved row, so a save that comes back re-seeds the form. */}
          {project ? (
            <ProjectSettings key={project.updated_at ?? project.id} project={project} />
          ) : (
            <div className="space-y-6">
              <Skeleton className="h-80 w-full rounded-2xl" />
              <Skeleton className="h-64 w-full rounded-2xl" />
            </div>
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}
