"use client";

import { useState } from "react";
import { Check, FolderKanban, Plus } from "lucide-react";
import { useTranslations } from "next-intl";

import { EmptyIllustration } from "@/components/illustrations/empty-illustration";
import { ProjectAvatar } from "@/components/projects/project-avatar";
import { ErrorNotice } from "@/components/states/error-notice";
import { Button, Skeleton, useDebounced } from "@/components/ui";
import { MENU_BUTTON_HOVER, MENU_ROW } from "@/components/ui/control-styles";
import { usePermissions } from "@/hooks/use-permissions";
import { useProjects } from "@/hooks/use-projects";
import { getErrorMessage } from "@/lib/api-error";
import { cn } from "@/lib/utils";
import { Perm } from "@/types/permissions";
import type { Project } from "@/types/projects";

/**
 * The projects a new chat can start in, beside the `+` menu's row: found, picked
 * or made without leaving the message. A phone has the full picker instead.
 */
export function ProjectPanel({
  selectedId,
  onPick,
  onCreate,
}: {
  selectedId: string | null;
  onPick: (project: Project | null) => void;
  onCreate: () => void;
}) {
  const t = useTranslations("projects");
  const common = useTranslations("common");
  const errors = useTranslations("errors");
  const { can } = usePermissions();
  const [query, setQuery] = useState("");
  const search = useDebounced(query);
  const { projects, isLoading, error, refetch } = useProjects({ search, limit: 50 });
  // One that can only be read would take the first message and refuse it.
  const usable = projects.filter((project) => project.can_use);

  return (
    <div className="flex h-80 flex-col">
      <div className="border-border flex h-12 shrink-0 items-center gap-2 border-b pr-1.5 pl-3.5">
        <input
          type="text"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder={t("search")}
          aria-label={t("search")}
          className="placeholder:text-muted-foreground min-w-0 flex-1 bg-transparent text-sm outline-none"
        />
        {can(Perm.projectsCreate) && (
          <Button type="button" variant="ghost" size="sm" onClick={onCreate}>
            <Plus aria-hidden />
            {t("newProject")}
          </Button>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-1.5">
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
                <button type="button" onClick={() => onPick(null)} className={ROW}>
                  <span className="size-6 shrink-0" aria-hidden />
                  {t("noProject")}
                </button>
              </li>
            )}
            {usable.map((project) => (
              <li key={project.id}>
                <button
                  type="button"
                  aria-pressed={project.id === selectedId}
                  onClick={() => onPick(project)}
                  className={ROW}
                >
                  <ProjectAvatar name={project.name} size="sm" />
                  <span className="min-w-0 flex-1 truncate">{project.name}</span>
                  {project.id === selectedId && <Check className="size-4 shrink-0" aria-hidden />}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

const ROW = cn(
  MENU_ROW,
  MENU_BUTTON_HOVER,
  "focus-visible:ring-ring min-h-10 w-full gap-2.5 text-left focus-visible:ring-2 focus-visible:ring-inset",
);
