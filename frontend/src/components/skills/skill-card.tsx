"use client";

import { PhoneResourceRow, PhoneResourceIcon } from "@/components/ui/phone-resource-row";
import { usePhoneLayout } from "@/hooks/use-phone-layout";

import Link from "next/link";
import { RESOURCE_CARD_TRIGGER } from "@/components/ui/resource-card";
import { BookOpen, Tag } from "lucide-react";
import { useTranslations } from "next-intl";
import { Badge, BlankPeek, ResourceCard, DocPeek, TextPeek } from "@/components/ui";
import { AddToAgent } from "@/components/agents/add-to-agent";
import { UsedBy } from "@/components/agents/used-by";
import { AudienceChip, useAudienceAccess } from "@/components/sharing/audience-chip";
import { FindingActions, FindingSlot, type FindingAction } from "@/components/housekeeping";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import type { SkillSummary } from "@/types/providers";
import { categoryLabel } from "@/components/skills/category-input";
import { SkillGitHubBadge, gitHubState } from "@/components/skills/skill-github-badge";
import { ROUTES } from "@/lib/constants";

interface SkillCardProps {
  skill: SkillSummary;
  /** The open housekeeping suggestion about this skill, if any. */
  finding?: HousekeepingFinding;
  /** What the suggestion's Review menu offers; no menu without them. */
  actions?: FindingAction[];
  onOpen?: () => void;
}

/** Preview, usage and the next action, with concise metadata beside the action. */
export function SkillCard({ skill, finding, actions, onOpen }: SkillCardProps) {
  const t = useTranslations("skills");
  const access = useAudienceAccess(skill.visibility, skill.shared_groups);
  if (usePhoneLayout()) {
    return (
      <PhoneResourceRow
        name={skill.name}
        subtitle={skill.github ? t(`github.state.${gitHubState(skill.github)}`) : undefined}
        href={ROUTES.SKILL_DETAIL(skill.id)}
        access={access}
        avatar={
          <PhoneResourceIcon>
            <BookOpen />
          </PhoneResourceIcon>
        }
        archived={skill.archived_at ? t("archivedBadge") : undefined}
        actions={
          finding && actions ? <FindingActions finding={finding} actions={actions} /> : undefined
        }
      />
    );
  }
  const preview = (
    <>
      <DocPeek
        sheets={skill.file_count}
        badge={skill.file_count > 0 ? t("moreFiles", { count: skill.file_count }) : undefined}
        className="h-32"
      >
        {skill.excerpt ? <TextPeek source={skill.excerpt} /> : <BlankPeek />}
      </DocPeek>
      <span className="flex w-full min-w-0 flex-1 flex-col gap-1.5 p-5">
        <span className="flex min-w-0 flex-wrap items-center gap-2">
          <span
            className="text-foreground max-w-full truncate text-base font-semibold"
            title={skill.name}
          >
            {skill.name}
          </span>
          {skill.archived_at && !finding && <Badge variant="secondary">{t("archivedBadge")}</Badge>}
          {skill.github && <SkillGitHubBadge status={skill.github} />}
          {skill.built_in && <Badge variant="secondary">built-in</Badge>}
          {skill.architect && (
            <Badge variant="outline" title={t("architectHint")}>
              {t("architect")}
            </Badge>
          )}
        </span>
        {finding && <FindingSlot finding={finding} />}
        <span className="text-foreground/85 line-clamp-3 min-h-16 text-sm leading-relaxed">
          {skill.description}
        </span>
      </span>
    </>
  );
  return (
    <ResourceCard className="peek-card group isolate overflow-hidden p-0">
      {onOpen ? (
        <button
          type="button"
          data-press-feedback="quiet"
          onClick={onOpen}
          className={RESOURCE_CARD_TRIGGER}
        >
          {preview}
        </button>
      ) : (
        <Link href={ROUTES.SKILL_DETAIL(skill.id)} className={RESOURCE_CARD_TRIGGER}>
          {preview}
        </Link>
      )}
      <UsedBy
        agents={skill.used_by}
        drafted={skill.drafted_by}
        className="text-foreground/85 mx-5 mb-4 gap-2"
      />
      <div className="flex flex-wrap items-center justify-between gap-3 border-t px-5 py-4">
        <div className="text-muted-foreground flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-xs">
          {skill.category !== null && (
            <span className="inline-flex items-center gap-1">
              <Tag className="size-3.5" aria-hidden />
              {categoryLabel(skill.category)}
            </span>
          )}
          <AudienceChip visibility={skill.visibility} groups={skill.shared_groups} />{" "}
        </div>
        <span className="relative z-10 ml-auto flex shrink-0 items-center gap-2">
          {finding && actions && <FindingActions finding={finding} actions={actions} />}
          <AddToAgent
            resource={{ kind: "skill", id: skill.id }}
            name={skill.name}
            has={skill.used_by?.map((usage) => usage.id)}
            className="h-8"
          />
        </span>
      </div>
    </ResourceCard>
  );
}
