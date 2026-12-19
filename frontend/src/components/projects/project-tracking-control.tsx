"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { ListChecks } from "lucide-react";
import { Button } from "@/components/ui";
import { useProjectTracking } from "@/hooks/use-project-tracking";
import { useChanged } from "@/hooks/use-changed";
import { usePermissions } from "@/hooks/use-permissions";
import { canSetUpTracker } from "@/lib/project-tracking-eligibility";
import type { Project } from "@/types/projects";
import { ROUTES } from "@/lib/constants";
import { ProjectTrackingDialog } from "./project-tracking-dialog";

/**
 * The project's tracker: a link to its tracking agent once there is one, and
 * otherwise the way to set one up. The task board itself lives in the
 * project's Tasks tab.
 */
export function ProjectTrackingControl({ project }: { project: Project }) {
  const t = useTranslations("projects.tracking");
  const { can } = usePermissions();
  const { data, isLoading, error, refetch, create } = useProjectTracking(project.id);
  const [open, setOpen] = useState(false);
  const canCreate = project.can_use && canSetUpTracker(can, project.can_edit_task_board);
  if (useChanged(canCreate) && !canCreate) setOpen(false);
  if (!error && !data && !canCreate) return null;
  return (
    <span data-tour="project-tracking" className="inline-flex max-md:w-full">
      {error ? (
        <Button variant="outline" onClick={() => void refetch()}>
          <ListChecks className="size-4" aria-hidden />
          <span>{t("loadFailed")}</span>
        </Button>
      ) : data ? (
        <Button variant="outline" asChild>
          <Link href={ROUTES.AGENT_DETAIL(data.agent_id)}>
            <ListChecks className="size-4" aria-hidden />
            <span>{t("openTracker")}</span>
          </Link>
        </Button>
      ) : (
        <Button
          variant="outline"
          disabled={isLoading}
          onClick={() => setOpen(true)}
          data-tour="project-tracking-create"
        >
          <ListChecks className="size-4" aria-hidden />
          <span>{t("title")}</span>
        </Button>
      )}
      {open && canCreate && (
        <ProjectTrackingDialog
          project={project}
          pending={create.isPending}
          onClose={() => setOpen(false)}
          onCreate={(input, onSuccess) => create.mutate(input, { onSuccess })}
        />
      )}
    </span>
  );
}
