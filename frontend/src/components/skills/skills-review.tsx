"use client";

import { useState } from "react";
import { BookOpen } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { FindingActions, FindingBadge, type FindingAction } from "@/components/housekeeping";
import { ErrorState } from "@/components/states";
import { CatalogLoading } from "@/components/states/catalog-loading";
import { Button, ConfirmDialog, ListCardEmpty } from "@/components/ui";
import { useHousekeepingFindings } from "@/hooks/use-housekeeping-findings";
import { useSkillForkArchive } from "@/hooks/use-skill-archive";
import { useSkill } from "@/hooks/use-skills";
import { getErrorMessage } from "@/lib/api-error";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import { ArchiveSkillDialog } from "./archive-skill-dialog";

const SKILL_TYPES = ["skill", "skill_fork"] as const;

/** The skill a suggestion is about: the skill itself, or the one a fork belongs to. */
export function skillOf(finding: HousekeepingFinding): string {
  return finding.resource_type === "skill_fork"
    ? String(finding.params.skill_id)
    : finding.resource_id;
}

function DeleteArchivedSkill({
  finding,
  onClose,
}: {
  finding: HousekeepingFinding;
  onClose: () => void;
}) {
  const t = useTranslations("housekeeping.delete");
  const tErrors = useTranslations("errors");
  const { remove } = useSkill(finding.resource_id);
  return (
    <ConfirmDialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("title", { name: finding.resource_name })}
      description={t("skillDescription")}
      confirmLabel={t("confirm")}
      confirmText={finding.resource_name}
      destructive
      loading={remove.isPending}
      onConfirm={async () => {
        try {
          await remove.mutateAsync();
          onClose();
        } catch (error) {
          toast.error(getErrorMessage(error, tErrors));
        }
      }}
    />
  );
}

/**
 * The skills and forks housekeeping suggests reviewing, read from the suggestions
 * themselves: the skill list is paged by the server, so it cannot be filtered here.
 */
export function SkillsReview({ search, onOpen }: { search: string; onOpen: (id: string) => void }) {
  const t = useTranslations("housekeeping");
  const tPage = useTranslations("pages.skills");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const suggestions = useHousekeepingFindings(SKILL_TYPES);
  const archiveFork = useSkillForkArchive();
  const [archiving, setArchiving] = useState<HousekeepingFinding | null>(null);
  const [deleting, setDeleting] = useState<HousekeepingFinding | null>(null);

  if (suggestions.isLoading) return <CatalogLoading kind="document" />;
  if (suggestions.error) {
    return (
      <ErrorState
        description={getErrorMessage(suggestions.error, tErrors)}
        cta={{ label: tc("retry"), onClick: suggestions.refetch }}
      />
    );
  }
  const needle = search.trim().toLowerCase();
  const listed = suggestions.findings.filter(
    (finding) =>
      !needle ||
      finding.resource_name.toLowerCase().includes(needle) ||
      String(finding.params.skill_name ?? "")
        .toLowerCase()
        .includes(needle),
  );
  if (listed.length === 0) {
    return (
      <ListCardEmpty
        icon={BookOpen}
        title={needle ? tPage("noSkillMatches") : tPage("nothingToReview")}
        description={needle ? undefined : tPage("nothingToReviewDescription")}
      />
    );
  }

  const actionsFor = (finding: HousekeepingFinding): FindingAction[] => {
    if (finding.resource_type === "skill_fork") {
      return [
        {
          key: "archive",
          label: t("actions.archiveFork"),
          onSelect: () =>
            archiveFork.mutate({ skillId: skillOf(finding), forkId: finding.resource_id }),
        },
      ];
    }
    if (finding.reason_key === "archived_long") {
      return [
        {
          key: "delete",
          label: t("actions.delete"),
          destructive: true,
          onSelect: () => setDeleting(finding),
        },
      ];
    }
    return [{ key: "archive", label: t("actions.archive"), onSelect: () => setArchiving(finding) }];
  };

  return (
    <>
      <ul className="divide-border divide-y">
        {listed.map((finding) => (
          <li key={finding.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <span className="flex min-w-0 flex-wrap items-center gap-2">
              <Button
                variant="link"
                className="h-auto truncate p-0 font-medium"
                onClick={() => onOpen(skillOf(finding))}
              >
                {finding.resource_type === "skill_fork"
                  ? tPage("forkOf", {
                      fork: finding.resource_name,
                      skill: String(finding.params.skill_name),
                    })
                  : finding.resource_name}
              </Button>
              <FindingBadge finding={finding} />
            </span>
            <FindingActions finding={finding} actions={actionsFor(finding)} />
          </li>
        ))}
      </ul>
      {archiving && (
        <ArchiveSkillDialog
          skill={{ id: archiving.resource_id, name: archiving.resource_name }}
          open
          onOpenChange={(open) => !open && setArchiving(null)}
        />
      )}
      {deleting && <DeleteArchivedSkill finding={deleting} onClose={() => setDeleting(null)} />}
    </>
  );
}
