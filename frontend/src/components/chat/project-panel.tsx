"use client";

import { useState } from "react";
import { Check, FolderKanban, Plus } from "lucide-react";
import { useTranslations } from "next-intl";

import { EmptyIllustration } from "@/components/illustrations/empty-illustration";
import { ProjectAvatar } from "@/components/projects/project-avatar";
import { ErrorNotice } from "@/components/states/error-notice";
import { Button, Skeleton, useDebounced } from "@/components/ui";
import { usePermissions } from "@/hooks/use-permissions";
import { useProjects } from "@/hooks/use-projects";
import { getErrorMessage } from "@/lib/api-error";
import { Perm } from "@/types/permissions";
import type { Project } from "@/types/projects";
import { CHOICE_ROW, ChoicePanel } from "@/components/ui/choice-panel";

/**
 * The projects a new chat can start in, beside the `+` menu's row: found, picked
 * or made without leaving the message. A phone has the full picker instead.
 */
export function ProjectPanel({
  selectedId,
  onPick,
  onCreate,
  filter = false,
}: {
  selectedId: string | null;
  onPick: (project: Project | null) => void;
  /** Making one from here, where that is offered. */
  onCreate?: () => void;
  /** It narrows a list: a project that can only be read is a choice too. */
  filter?: boolean;
}) {
  const t = useTranslations("projects");
  const common = useTranslations("common");
  const errors = useTranslations("errors");
  const { can } = usePermissions();
  const [query, setQuery] = useState("");
  const search = useDebounced(query);
  const { projects, isLoading, error, refetch } = useProjects({ search, limit: 50 });
  // One that can only be read would take the first message and refuse it.
  const usable = projects.filter((project) => filter || project.can_use);

  return (
    <ChoicePanel
      label={t("search")}
      query={query}
      onQuery={setQuery}
      action={
        onCreate &&
        can(Perm.projectsCreate) && (
          <Button type="button" variant="ghost" size="sm" onClick={onCreate}>
            <Plus aria-hidden />
            {t("newProject")}
          </Button>
        )
      }
    >
      {isLoading ? (
        <div className="space-y-1.5 p-1">
          {[0, 1, 2].map((row) => (
            <Skeleton key={row} className="h-9 w-full rounded-xl" />
          ))}
        </div>
      ) : error ? (
        <ErrorNotice
          frameless
          className="p-2"
          action={
            <Button type="button" variant="ghost" size="sm" onClick={() => void refetch()}>
              {common("retry")}
            </Button>
          }
        >
          {getErrorMessage(error, errors)}
        </ErrorNotice>
      ) : usable.length === 0 ? (
        <div className="flex h-full flex-col items-center justify-center gap-1 text-center text-sm">
          <EmptyIllustration icon={FolderKanban} />
          {t(search.trim() ? "noMatches" : "noProjectsYet")}
        </div>
      ) : (
        <ul>
          {selectedId !== null && (
            <li>
              <button type="button" onClick={() => onPick(null)} className={CHOICE_ROW}>
                <span className="size-6 shrink-0" aria-hidden />
                {t(filter ? "filterEvery" : "noProject")}
              </button>
            </li>
          )}
          {usable.map((project) => (
            <li key={project.id}>
              <button
                type="button"
                aria-pressed={project.id === selectedId}
                onClick={() => onPick(project)}
                className={CHOICE_ROW}
              >
                <ProjectAvatar name={project.name} size="sm" />
                <span className="min-w-0 flex-1 truncate">{project.name}</span>
                {project.id === selectedId && <Check className="size-4 shrink-0" aria-hidden />}
              </button>
            </li>
          ))}
        </ul>
      )}
    </ChoicePanel>
  );
}
