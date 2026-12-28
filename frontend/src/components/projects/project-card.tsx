"use client";

import { PhoneResourceRow } from "@/components/ui/phone-resource-row";
import { usePhoneLayout } from "@/hooks/use-phone-layout";

import { ProjectAvatar, splitLeadingEmoji } from "@/components/projects/project-avatar";

import { useTranslations } from "next-intl";
import Link from "next/link";

import { AudienceChip, useAudienceAccess } from "@/components/sharing/audience-chip";
import {
  ResourceCard,
  ResourceCardHeader,
  ResourceCardDescription,
  ResourceCardFooter,
} from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import type { Project } from "@/types/projects";

/**
 * One project in the grid: what it is for, how many of the reader's chats it
 * holds, the agent a new chat starts with, and who else works in it.
 */
export function ProjectCard({ project }: { project: Project }) {
  const t = useTranslations("projects");
  const access = useAudienceAccess(project.visibility, project.shared_groups);
  if (usePhoneLayout()) {
    return (
      <PhoneResourceRow
        href={ROUTES.PROJECT_DETAIL(project.id)}
        name={project.name}
        access={access}
        avatar={<ProjectAvatar name={project.name} size="lg" />}
      />
    );
  }
  return (
    <ResourceCard className="p-0">
      <Link
        href={ROUTES.PROJECT_DETAIL(project.id)}
        className="flex h-full flex-1 flex-col rounded-[inherit] p-4 focus-visible:outline-offset-[-2px]"
      >
        <ResourceCardHeader>
          <ProjectAvatar name={project.name} size="lg" />
          <div className="min-w-0 flex-1 space-y-0.5">
            <h3 className="truncate text-sm leading-5 font-semibold">
              {splitLeadingEmoji(project.name).rest}
            </h3>
            <AudienceChip visibility={project.visibility} groups={project.shared_groups} />
          </div>
        </ResourceCardHeader>
        {project.description && (
          <ResourceCardDescription className="mb-0 flex-none">
            {project.description}
          </ResourceCardDescription>
        )}
        {(project.default_agent_name || project.chat_count > 0) && (
          <ResourceCardFooter className="text-muted-foreground text-xs">
            {project.default_agent_name && (
              <span className="min-w-0 truncate">
                {t("startsWith", { agent: project.default_agent_name })}
              </span>
            )}
            {project.chat_count > 0 && (
              <span className="ms-auto shrink-0">
                {t("chatCount", { count: project.chat_count })}
              </span>
            )}
          </ResourceCardFooter>
        )}
      </Link>
    </ResourceCard>
  );
}
