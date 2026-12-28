"use client";

import { PhoneResourceRow } from "@/components/ui/phone-resource-row";
import { usePhoneLayout } from "@/hooks/use-phone-layout";

import { ProjectAvatar } from "@/components/projects/project-avatar";

import { ChatIcon as MessageSquare } from "@/components/icons/product-icons";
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
  const avatar = <ProjectAvatar name={project.name} size="lg" />;
  if (usePhoneLayout()) {
    return (
      <PhoneResourceRow
        href={ROUTES.PROJECT_DETAIL(project.id)}
        name={project.name}
        access={access}
        avatar={avatar}
      />
    );
  }
  return (
    <ResourceCard className="min-h-52 p-0 max-sm:min-h-0">
      <Link
        href={ROUTES.PROJECT_DETAIL(project.id)}
        className="flex h-full flex-1 flex-col rounded-[inherit] p-3.5 focus-visible:outline-offset-[-2px] sm:p-5"
      >
        <ResourceCardHeader>
          {avatar}
          <div className="min-w-0 flex-1 space-y-1.5">
            <h3 className="line-clamp-2 font-semibold break-words">{project.name}</h3>
            <AudienceChip visibility={project.visibility} groups={project.shared_groups} />
          </div>
        </ResourceCardHeader>
        {project.description && (
          <ResourceCardDescription className="my-3 line-clamp-2 sm:my-4">
            {project.description}
          </ResourceCardDescription>
        )}
        <ResourceCardFooter className="text-muted-foreground border-0 pt-0 text-xs max-sm:mt-3">
          <span className="flex items-center gap-1">
            <MessageSquare className="size-3.5" aria-hidden />
            {t("chatCount", { count: project.chat_count })}
          </span>
          {project.default_agent_name && (
            <span className="min-w-0 truncate">
              {t("startsWith", { agent: project.default_agent_name })}
            </span>
          )}
        </ResourceCardFooter>
      </Link>
    </ResourceCard>
  );
}
