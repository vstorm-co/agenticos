"use client";

import { useState } from "react";
import { FolderKanban } from "lucide-react";
import { useTranslations } from "next-intl";

import { ProjectPanel } from "@/components/chat/project-panel";
import { ProjectPickerDialog } from "@/components/projects/project-picker-dialog";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui";
import { BESIDE, FilterRow } from "@/components/ui/filter-menu";
import { usePermissions } from "@/hooks/use-permissions";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { useProject } from "@/hooks/use-projects";
import { Perm } from "@/types/permissions";
import type { Project } from "@/types/projects";

/** The project a list is narrowed to, picked as the composer's `+` picks one; the URL owns it. */
export function ProjectFilter({
  value,
  onChange,
}: {
  value: string | null;
  onChange: (id: string | null) => void;
}) {
  const t = useTranslations("projects");
  const { can } = usePermissions();
  const phone = usePhoneLayout();
  const [open, setOpen] = useState(false);
  if (!can(Perm.projectsView)) return null;
  const pick = (project: Project | null) => {
    setOpen(false);
    onChange(project?.id ?? null);
  };
  const row = {
    icon: FolderKanban,
    label: t("project"),
    value: value ? <SelectedProject id={value} /> : t("filterEvery"),
  };
  if (phone)
    return (
      <>
        <FilterRow {...row} onClick={() => setOpen(true)} />
        <ProjectPickerDialog
          open={open}
          onOpenChange={setOpen}
          selectedId={value}
          onPick={pick}
          includeReadOnly
        />
      </>
    );
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <FilterRow {...row} />
      </PopoverTrigger>
      <PopoverContent
        {...BESIDE}
        collisionPadding={12}
        aria-label={row.label}
        className="w-80 overflow-hidden p-0"
      >
        <ProjectPanel selectedId={value} onPick={pick} filter />
      </PopoverContent>
    </Popover>
  );
}

function SelectedProject({ id }: { id: string }) {
  const { project } = useProject(id);
  const t = useTranslations("projects");
  return <>{project?.name ?? t("project")}</>;
}
