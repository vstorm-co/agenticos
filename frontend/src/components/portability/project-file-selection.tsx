"use client";

import { useTranslations } from "next-intl";
import { useProjectFiles } from "@/hooks/use-projects";
import { Checkbox, Label } from "@/components/ui";

export function ProjectFileSelection({
  projectId,
  selected,
  busy,
  onChange,
}: {
  projectId: string;
  selected: string[];
  busy: boolean;
  onChange: (paths: string[]) => void;
}) {
  const t = useTranslations("portability");
  const { files, isLoading, error } = useProjectFiles(projectId);
  const items =
    files?.items
      .map((item) => item.path.replace(/^\/+|\/+$/g, "") + (item.is_dir ? "/" : ""))
      .filter((path) => path !== "/" && path.length <= 512)
      .filter((path) => !path.split("/").some((part) => part.startsWith("."))) ?? [];
  if (isLoading) return <p role="status">{t("loading")}</p>;
  if (error || files?.unreadable_reason || files?.truncated)
    return (
      <p role="alert" className="text-muted-foreground text-sm">
        {t("projectFilesUnavailable")}
      </p>
    );
  if (!items.length) return null;
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-medium">{t("projectFiles")}</legend>
      <p className="text-muted-foreground text-xs">{t("projectFilesHint")}</p>
      <div className="max-h-44 divide-y overflow-y-auto rounded-xl border">
        {items.map((path) => (
          <Label key={path} className="flex items-center gap-3 px-3 py-2.5 font-normal">
            <Checkbox
              checked={selected.includes(path)}
              disabled={busy || (selected.length >= 500 && !selected.includes(path))}
              onCheckedChange={(checked) =>
                onChange(checked ? [...selected, path] : selected.filter((name) => name !== path))
              }
            />
            <span className="min-w-0 break-all">{path}</span>
          </Label>
        ))}
      </div>
    </fieldset>
  );
}
