"use client";

import { useId } from "react";
import { useTranslations } from "next-intl";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { ContextHelp } from "@/components/ui/context-help";
import { useLocalFolders } from "@/hooks/use-desktop";
import type { LocalGrant } from "@/lib/desktop/commands";

/**
 * Whether the chosen folder's AGENTS.md and CLAUDE.md are the person's own.
 *
 * Off by default: a folder may be a repository somebody else wrote, so its files reach
 * the agent as information about the repository until the person claims them.
 */
export function FolderInstructionsChoice({ grant }: { grant: LocalGrant }) {
  const t = useTranslations("chat.controls.workOn");
  const { ownInstructions } = useLocalFolders();
  const id = useId();
  return (
    <div className="flex items-start gap-2 px-3 py-1.5">
      <Checkbox
        id={id}
        checked={grant.own_instructions === true}
        disabled={ownInstructions.isPending}
        onCheckedChange={(on) => ownInstructions.mutate({ path: grant.path, own: on === true })}
        className="mt-0.5"
      />
      <Label htmlFor={id} className="text-xs leading-snug font-normal">
        {t("ownInstructions")}
      </Label>
      <ContextHelp>{t("ownInstructionsHelp")}</ContextHelp>
    </div>
  );
}
