"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";

import { ProjectAvatar, splitLeadingEmoji } from "@/components/projects/project-avatar";
import { ShareResourceButton } from "@/components/sharing/share-resource-button";
import { Button } from "@/components/ui";
import { useProject, useProjectFiles } from "@/hooks/use-projects";
import { ROUTES } from "@/lib/constants";
import type { Project } from "@/types/projects";
import { ResultCard, ResultFacts, ResultFooter, ResultHeader } from "./result-card";
import { ResultGate } from "./result-gate";

/** A project the turn set up: what is in it, what its agents are told and who is in. */
export function ProjectResult({ id, title }: { id: string; title: string | null }) {
  const { project, isLoading, error, refetch } = useProject(id);
  return (
    <ResultGate
      data={project}
      isLoading={isLoading}
      error={error}
      retry={refetch}
      title={title}
      href={ROUTES.PROJECT_DETAIL(id)}
    >
      {(loaded) => <ProjectCard project={loaded} />}
    </ResultGate>
  );
}

function ProjectCard({ project }: { project: Project }) {
  const t = useTranslations("chat.resultCards");
  const { files } = useProjectFiles(project.id);
  const name = splitLeadingEmoji(project.name).rest;
  return (
    <ResultCard label={project.name}>
      <ResultHeader
        mark={<ProjectAvatar name={project.name} size="lg" />}
        title={name}
        subtitle={project.description || t("project.kind")}
        action={
          <Button asChild size="sm" variant="secondary">
            <Link href={ROUTES.PROJECT_DETAIL(project.id)}>{t("project.open")}</Link>
          </Button>
        }
      />
      <ResultFacts
        facts={[
          { label: t("project.files"), value: files ? files.total : t("project.unknown") },
          { label: t("project.chats"), value: project.chat_count },
          { label: t("project.agent"), value: project.default_agent_name ?? t("project.anyAgent") },
        ]}
      />
      {project.instructions && (
        <div className="px-4 pb-4 text-sm">
          <p className="text-muted-foreground text-xs">{t("project.instructions")}</p>
          <p className="mt-1 line-clamp-3 whitespace-pre-line">{project.instructions}</p>
        </div>
      )}
      <ResultFooter>
        <span className="text-muted-foreground min-w-0 flex-1 truncate text-[13px]">
          {t(`audience.${project.visibility}`)}
        </span>
        <ShareResourceButton
          resourceType="project"
          resourceId={project.id}
          name={project.name}
          canManage={project.can_edit}
          className="h-8.5 text-[13px]"
        />
      </ResultFooter>
    </ResultCard>
  );
}
