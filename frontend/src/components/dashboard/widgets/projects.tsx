"use client";

import { ProjectAvatar } from "@/components/projects/project-avatar";

import { useLocale, useTranslations } from "next-intl";

import { useProjects } from "@/hooks/use-projects";
import { ROUTES } from "@/lib/constants";
import { timeAgo } from "@/lib/utils";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { CardRows } from "../primitives/card-rows";
import type { DashboardWidgetProps } from "./types";

/** The most recent projects; the page behind "see all" has the rest. */
const SHOWN = 4;

/**
 * The reader's projects, most recently changed first: where their ongoing work
 * is, and a click from a new chat in it.
 */
export function ProjectsWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const tProjects = useTranslations("projects");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const { projects, isLoading, error, refetch } = useProjects({ limit: SHOWN });

  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : projects.length === 0 ? (
        <WidgetEmpty widget="projects" />
      ) : (
        <CardRows
          next="projects"
          rows={projects.map((project) => {
            const active = project.last_active_at ?? project.updated_at ?? project.created_at;
            return {
              id: project.id,
              mark: <ProjectAvatar name={project.name} size="md" />,
              title: project.name,
              sub: [
                tProjects("chatCount", { count: project.chat_count }),
                active === null ? null : timeAgo(active, tTime, locale),
              ]
                .filter(Boolean)
                .join(" · "),
              href: ROUTES.PROJECT_DETAIL(project.id),
            };
          })}
        />
      )}
    </WidgetFrame>
  );
}
