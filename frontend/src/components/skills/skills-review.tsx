"use client";

import { useState, type ReactNode } from "react";
import { BookOpen } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { UsageCard, type FindingAction } from "@/components/housekeeping";
import { ErrorState } from "@/components/states";
import { CatalogLoading } from "@/components/states/catalog-loading";
import { ConfirmDialog, ListCardEmpty } from "@/components/ui";
import { useHousekeepingFindings } from "@/hooks/use-housekeeping-findings";
import { useSkillForkArchive } from "@/hooks/use-skill-archive";
import { useSkill, useSkillsByIds } from "@/hooks/use-skills";
import { getErrorMessage } from "@/lib/api-error";
import type { HousekeepingFinding, HousekeepingResourceType } from "@/lib/housekeeping-api";
import { ArchiveSkillDialog } from "./archive-skill-dialog";
import { SkillCard } from "./skill-card";

const SKILL_TYPES = ["skill", "skill_fork"] as const;
const NO_TYPES: readonly HousekeepingResourceType[] = [];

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
 * The skill's Usage card, with its own suggestion or, failing that, one about a fork
 * of it, and the Review menu: archive or delete the skill through the page's own
 * dialogs, or archive the fork. For a reader who may edit the skill.
 */
export function SkillReview({
  skillId,
  onArchive,
  onDelete,
}: {
  skillId: string;
  onArchive: () => void;
  onDelete: () => void;
}) {
  const t = useTranslations("housekeeping.actions");
  const { findings } = useHousekeepingFindings(SKILL_TYPES);
  const archiveFork = useSkillForkArchive();
  const finding =
    findings.find((each) => each.resource_type === "skill" && each.resource_id === skillId) ??
    findings.find((each) => each.resource_type === "skill_fork" && skillOf(each) === skillId);
  let actions: FindingAction[] = [];
  if (finding?.resource_type === "skill_fork") {
    actions = [
      {
        key: "archive",
        label: t("archiveFork"),
        onSelect: () => archiveFork.mutate({ skillId, forkId: finding.resource_id }),
      },
    ];
  } else if (finding?.reason_key === "archived_long") {
    actions = [{ key: "delete", label: t("delete"), destructive: true, onSelect: onDelete }];
  } else if (finding) {
    actions = [{ key: "archive", label: t("archive"), onSelect: onArchive }];
  }
  return (
    <UsageCard resourceType="skill" resourceId={skillId} review={finding && { finding, actions }} />
  );
}

/**
 * The skills and forks housekeeping suggests reviewing, as the catalog's own cards.
 * The skill list is paged by the server, so the cards are asked for by the ids the
 * suggestions name; a fork's suggestion sits on the card of the skill it belongs to.
 * Read once by the page, which counts the cards, and handed to `SkillsReview`.
 */
export function useSkillsReview(search: string, enabled: boolean) {
  const suggestions = useHousekeepingFindings(enabled ? SKILL_TYPES : NO_TYPES);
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
  const liveCards = useSkillsByIds({ search, ids: live });
  const archivedCards = useSkillsByIds({ search, ids: archived, archived: true });

  return {
    bySkill,
    cards: [...liveCards.skills, ...archivedCards.skills],
    reading: suggestions.isLoading || liveCards.isLoading || archivedCards.isLoading,
    error: suggestions.error ?? liveCards.error ?? archivedCards.error,
    refetch: () => {
      suggestions.refetch();
      liveCards.refetch();
      archivedCards.refetch();
    },
  };
}

export function SkillsReview({
  review: { bySkill, cards, reading, error, refetch },
  search,
  onOpen,
}: {
  review: ReturnType<typeof useSkillsReview>;
  search: string;
  onOpen: (id: string) => void;
}) {
  const tPage = useTranslations("pages.skills");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const { actionsFor, dialogs } = useSkillFindingActions();
  if (reading) return <CatalogLoading kind="document" />;
  if (error) {
    return (
      <ErrorState
        description={getErrorMessage(error, tErrors)}
        cta={{ label: tc("retry"), onClick: refetch }}
      />
    );
  }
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
