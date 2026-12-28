"use client";

import { PhoneResourceRow, PhoneResourceIcon } from "@/components/ui/phone-resource-row";
import { usePhoneLayout } from "@/hooks/use-phone-layout";

import { Tag } from "lucide-react";
import { useTranslations } from "next-intl";
import { SkillIcon } from "@/components/icons/product-icons";
import { Badge } from "@/components/ui";
import { LibraryCard } from "@/components/agents/library-card";
import { useAudienceAccess } from "@/components/sharing/audience-chip";
import type { SkillSummary } from "@/types/providers";
import { categoryLabel } from "@/components/skills/category-input";
import { SkillGitHubBadge, gitHubState } from "@/components/skills/skill-github-badge";
import { ROUTES } from "@/lib/constants";

interface SkillCardProps {
  skill: SkillSummary;
  onOpen?: () => void;
}

export function SkillCard({ skill, onOpen }: SkillCardProps) {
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
            <SkillIcon />
          </PhoneResourceIcon>
        }
      />
    );
  }
  const details = [
    skill.file_count > 0 && <span key="files">{t("moreFiles", { count: skill.file_count })}</span>,
    skill.github && <SkillGitHubBadge key="github" status={skill.github} />,
    skill.architect && (
      <Badge key="architect" variant="outline" title={t("architectHint")}>
        {t("architect")}
      </Badge>
    ),
  ].filter(Boolean);
  return (
    <LibraryCard
      resource={{ kind: "skill", id: skill.id }}
      name={skill.name}
      description={skill.description}
      icon={SkillIcon}
      excerpt={skill.excerpt}
      sheets={skill.file_count}
      chip={skill.built_in ? t("builtIn") : undefined}
      meta={
        skill.category !== null && (
          <span className="inline-flex min-w-0 items-center gap-1">
            <Tag className="size-3.5 shrink-0" aria-hidden />
            <span className="truncate">{categoryLabel(skill.category)}</span>
          </span>
        )
      }
      details={details.length > 0 ? details : undefined}
      visibility={skill.visibility}
      groups={skill.shared_groups}
      usedBy={skill.used_by}
      draftedBy={skill.drafted_by}
      has={skill.used_by?.map((usage) => usage.id)}
      href={ROUTES.SKILL_DETAIL(skill.id)}
      onOpen={onOpen}
    />
  );
}
