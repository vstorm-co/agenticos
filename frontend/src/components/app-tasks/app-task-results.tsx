"use client";

import { FileX2 } from "lucide-react";
import { useTranslations } from "next-intl";

import { PresentedFileCard } from "@/components/files/presented-file-card";
import { asPresentedFile } from "@/lib/presented-file";
import type { AppTaskFile } from "@/types/app-task";

/**
 * The files a task's runs delivered, each opened where it is kept (#3712): a Project
 * task's are the Project's own files, so the App, Files and this list open the same
 * stored file under the same rules. A file deleted since keeps its line, as the
 * record of what the run delivered.
 */
export function AppTaskResults({ files }: { files: AppTaskFile[] }) {
  const t = useTranslations("artifacts.tasks");
  if (files.length === 0) {
    return <p className="text-muted-foreground text-sm">{t("noResults")}</p>;
  }
  return (
    <ul className="space-y-2">
      {[...files].reverse().map((file) => {
        const presented = file.available ? asPresentedFile(file.presented) : null;
        return (
          <li key={file.id}>
            {presented !== null ? (
              <PresentedFileCard file={presented} />
            ) : (
              <div className="text-muted-foreground flex items-center gap-3 rounded-xl border border-dashed p-2.5 text-sm">
                <FileX2 className="h-4 w-4 shrink-0" aria-hidden />
                <span className="min-w-0 flex-1 truncate">{file.filename}</span>
                <span className="text-xs">{t("resultDeleted")}</span>
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}
