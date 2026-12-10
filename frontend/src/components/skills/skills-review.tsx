"use client";

import { useState, type ReactNode } from "react";
import { BookOpen } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import type { FindingAction } from "@/components/housekeeping";
import { ErrorState } from "@/components/states";
import { CatalogLoading } from "@/components/states/catalog-loading";
import { ConfirmDialog, ListCardEmpty } from "@/components/ui";
import { useHousekeepingFindings } from "@/hooks/use-housekeeping-findings";
import { useSkillForkArchive } from "@/hooks/use-skill-archive";
import { useSkill, useSkills } from "@/hooks/use-skills";
import { getErrorMessage } from "@/lib/api-error";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import { ArchiveSkillDialog } from "./archive-skill-dialog";
import { SkillCard } from "./skill-card";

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
 * What a skill suggestion's Review menu offers, and the dialogs it opens: archive a
 * skill no run loads or a fork nobody reads, delete a skill archived long ago.
 */
export function useSkillFindingActions(): {
  actionsFor: (finding: HousekeepingFinding) => FindingAction[];
  dialogs: ReactNode;
} {
  const t = useTranslations("housekeeping");
  const archiveFork = useSkillForkArchive();
  const [archiving, setArchiving] = useState<HousekeepingFinding | null>(null);
  const [deleting, setDeleting] = useState<HousekeepingFinding | null>(null);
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
  const dialogs = (
    <>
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
  return { actionsFor, dialogs };
}

/**
 * The skills and forks housekeeping suggests reviewing, as the catalog's own cards.
 * The skill list is paged by the server, so the cards are asked for by the ids the
 * suggestions name; a fork's suggestion sits on the card of the skill it belongs to.
 */
export function SkillsReview({ search, onOpen }: { search: string; onOpen: (id: string) => void }) {
  const tPage = useTranslations("pages.skills");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const suggestions = useHousekeepingFindings(SKILL_TYPES);
  const { actionsFor, dialogs } = useSkillFindingActions();
  const bySkill = new Map<string, HousekeepingFinding>();
  for (const finding of suggestions.findings) {
    const skillId = skillOf(finding);
    if (!bySkill.has(skillId) || finding.resource_type === "skill") bySkill.set(skillId, finding);
  }
  const named = (archived: boolean) =>
    [...bySkill]
      .filter(([, finding]) => (finding.reason_key === "archived_long") === archived)
      .map(([skillId]) => skillId);
  const live = named(false);
  const archived = named(true);
  const liveCards = useSkills({ search, ids: live, limit: 100, enabled: live.length > 0 });
  const archivedCards = useSkills({
    search,
    ids: archived,
    archived: true,
    limit: 100,
    enabled: archived.length > 0,
  });

  const reading =
    suggestions.isLoading ||
    (live.length > 0 && liveCards.isLoading) ||
    (archived.length > 0 && archivedCards.isLoading);
  if (reading) return <CatalogLoading kind="document" />;
  const error = suggestions.error ?? liveCards.error ?? archivedCards.error;
  if (error) {
    return (
      <ErrorState
        description={getErrorMessage(error, tErrors)}
        cta={{
          label: tc("retry"),
          onClick: () => {
            suggestions.refetch();
            if (live.length > 0) void liveCards.refetch();
            if (archived.length > 0) void archivedCards.refetch();
          },
        }}
      />
    );
  }
  const cards = [
    ...(live.length > 0 ? liveCards.skills : []),
    ...(archived.length > 0 ? archivedCards.skills : []),
  ];
  if (cards.length === 0) {
    const searching = search.trim() !== "";
    return (
      <ListCardEmpty
        icon={BookOpen}
        title={searching ? tPage("noSkillMatches") : tPage("nothingToReview")}
        description={searching ? undefined : tPage("nothingToReviewDescription")}
      />
    );
  }

  return (
    <>
      <div className="rise-in grid grid-cols-1 items-stretch gap-3 md:grid-cols-2 xl:grid-cols-3">
        {cards.map((skill) => {
          const finding = bySkill.get(skill.id);
          return (
            <SkillCard
              key={skill.id}
              skill={skill}
              finding={finding}
              actions={finding ? actionsFor(finding) : undefined}
              onOpen={() => onOpen(skill.id)}
            />
          );
        })}
      </div>
      {dialogs}
    </>
  );
}
