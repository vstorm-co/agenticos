"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { ListChecks } from "lucide-react";
import { Button } from "@/components/ui";
import { useProjectTracking } from "@/hooks/use-project-tracking";
import { useChanged } from "@/hooks/use-changed";
import { usePermissions } from "@/hooks/use-permissions";
import { Perm } from "@/types/permissions";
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
  const canCreate = can(Perm.agentsEdit) && can(Perm.agentsPublish) && can(Perm.tablesCreate);
  if (useChanged(canCreate) && !canCreate) setOpen(false);
  if (!error && !data && !canCreate) return null;
  // The icon alone on a phone, where the label pushed "New chat" onto a second row.
  const label = "max-sm:sr-only";
  return (
    <span data-tour="project-tracking" className="inline-flex">
      {error ? (
        <Button variant="outline" onClick={() => void refetch()}>
          <ListChecks className="size-4" aria-hidden />
          <span className={label}>{t("loadFailed")}</span>
        </Button>
      ) : data ? (
        <Button variant="outline" asChild>
          <Link href={ROUTES.AGENT_DETAIL(data.agent_id)}>
            <ListChecks className="size-4" aria-hidden />
            <span className={label}>{t("openTracker")}</span>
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
          <span className={label}>{t("title")}</span>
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
