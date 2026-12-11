"use client";

import { useState } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { ArchiveRestore } from "lucide-react";

import { Button } from "@/components/ui/button";
import { NativeDisclosure } from "@/components/ui/native-disclosure";
import { useArchivedSkillForks, useSkillForkUnarchive } from "@/hooks/use-skill-archive";
import { getErrorMessage } from "@/lib/api-error";

/**
 * The skill's archived forks, closed until opened, each with Restore for a member who
 * may edit the skill. A restored fork keeps its name, which stayed taken meanwhile.
 */
export function ArchivedForks({ skillId, canRestore }: { skillId: string; canRestore: boolean }) {
  const t = useTranslations("skills.archivedForks");
  const tErrors = useTranslations("errors");
  const format = useFormatter();
  const [open, setOpen] = useState(false);
  const { forks, isLoading, error } = useArchivedSkillForks(skillId, open);
  const restore = useSkillForkUnarchive();
  return (
    <NativeDisclosure onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary data-tour="skill-archived-forks">{t("title")}</summary>
      <div className="mt-2 space-y-2 text-sm">
        {error ? (
          <p className="text-destructive">{getErrorMessage(error, tErrors)}</p>
        ) : isLoading ? (
          <p className="text-muted-foreground">{t("loading")}</p>
        ) : forks.length === 0 ? (
          <p className="text-muted-foreground">{t("none")}</p>
        ) : (
          <ul className="divide-y rounded-md border">
            {forks.map((fork) => (
              <li key={fork.id} className="flex items-center justify-between gap-3 px-3 py-2">
                <span className="min-w-0">
                  <span className="block truncate font-medium">{fork.name}</span>
                  {fork.archived_at !== null && (
                    <span className="text-muted-foreground text-xs">
                      {t("archivedOn", {
                        date: format.dateTime(new Date(fork.archived_at), { dateStyle: "medium" }),
                      })}
                    </span>
                  )}
                </span>
                {canRestore && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={restore.isPending}
                    onClick={() => restore.mutate({ skillId, forkId: fork.id })}
                  >
                    <ArchiveRestore className="mr-1.5 size-4" aria-hidden />
                    {t("restore")}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </NativeDisclosure>
  );
}
