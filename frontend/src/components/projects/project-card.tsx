"use client";

import { projectMark, splitLeadingEmoji } from "@/components/projects/project-avatar";
import { FolderPreview, PreviewBand, PreviewChip } from "@/components/ui/preview-band";
import { seedPastel } from "@/lib/avatar-blob";

import { useTranslations } from "next-intl";
import Link from "next/link";

import { AudienceChip } from "@/components/sharing/audience-chip";
import { ResourceCard, ResourceCardHeader, ResourceCardDescription } from "@/components/ui";
import { AgentFace } from "@/components/dashboard/agent-face";
import { ProjectProgress, ProjectStatus } from "@/components/projects/project-progress";
import { ROUTES } from "@/lib/constants";
import type { Project } from "@/types/projects";

/**
 * One project in the grid: what it is for, how many of the reader's chats it
 * holds, the agent a new chat starts with, and who else works in it.
 */
export function ProjectCard({ project }: { project: Project }) {
  const t = useTranslations("projects");
  return (
    <ResourceCard className="min-h-52 p-0 max-sm:min-h-0">
      <Link
        href={ROUTES.PROJECT_DETAIL(project.id)}
        className="flex h-full flex-1 flex-col rounded-[inherit] p-5 focus-visible:outline-offset-[-2px]"
      >
        <PreviewBand
          tint={seedPastel(project.id)}
          chip={
            project.chat_count > 0 ? (
              <PreviewChip>{t("chatCount", { count: project.chat_count })}</PreviewChip>
            ) : undefined
          }
        >
          <FolderPreview mark={projectMark(project.name)} />
        </PreviewBand>
        <ResourceCardHeader>
          <div className="min-w-0 flex-1 space-y-2">
            <h3 className="line-clamp-2 text-base font-semibold break-words">
              {splitLeadingEmoji(project.name).rest}
            </h3>
            <AudienceChip visibility={project.visibility} groups={project.shared_groups} />
          </div>
        </ResourceCardHeader>
        {project.description && (
          <ResourceCardDescription className="my-3 line-clamp-2 flex-none sm:mb-0">
            {project.description}
          </ResourceCardDescription>
        )}
        <div className="mt-auto space-y-3 pt-4">
          <ProjectProgress project={project} />
          <div className="flex min-h-7 items-center justify-between gap-3">
            <ProjectStatus project={project} />
            {project.default_agent_id && (
              <span
                className="shrink-0"
                title={t("startsWith", { agent: project.default_agent_name ?? "" })}
              >
                <AgentFace agentId={project.default_agent_id} className="size-7" />
              </span>
            )}
          </div>
        </div>
      </Link>
    </ResourceCard>
  );
}
