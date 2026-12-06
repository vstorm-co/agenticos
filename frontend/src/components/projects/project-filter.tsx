"use client";

import { useState } from "react";
import { FolderKanban, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui";
import { ProjectPickerDialog } from "@/components/projects/project-picker-dialog";
import { useProject } from "@/hooks/use-projects";
import { usePermissions } from "@/hooks/use-permissions";
import { Perm } from "@/types/permissions";

/** The same share-aware project picker used by chat; the URL owns the filter. */
export function ProjectFilter({
  value,
  onChange,
  fullLabel = false,
}: {
  value: string | null;
  onChange: (id: string | null) => void;
  fullLabel?: boolean;
}) {
  const t = useTranslations("projects");
  const ui = useTranslations("ui");
  const { can } = usePermissions();
  const [open, setOpen] = useState(false);
  if (!can(Perm.projectsView)) return null;
  return (
    <div className="flex gap-1">
      <Button
        variant={value ? "secondary" : "outline"}
        className={fullLabel ? "max-md:h-11 max-md:flex-1 max-md:justify-start" : undefined}
        onClick={() => setOpen(true)}
      >
        <FolderKanban aria-hidden className="size-4" />
        {/* An icon on a phone, so the filter shares the search row instead
            of taking a row of its own; the word stays for screen readers. */}
        {value ? (
          <SelectedProject id={value} />
        ) : (
          <span className={fullLabel ? undefined : "max-sm:sr-only"}>{t("title")}</span>
        )}
      </Button>
      {value && (
        <Button
          variant="ghost"
          size="icon"
          aria-label={ui("clearFilters")}
          onClick={() => onChange(null)}
        >
          <X aria-hidden />
        </Button>
      )}
      <ProjectPickerDialog
        open={open}
        onOpenChange={setOpen}
        selectedId={value}
        onPick={(project) => onChange(project?.id ?? null)}
        includeReadOnly
      />
    </div>
  );
}
function SelectedProject({ id }: { id: string }) {
  const { project } = useProject(id);
  const t = useTranslations("projects");
  return <span className="max-w-40 truncate">{project?.name ?? t("title")}</span>;
}
