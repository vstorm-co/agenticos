"use client";

import { useTranslations } from "next-intl";

import { BrandIcon } from "@/components/icons/brand-icon";
import { Badge } from "@/components/ui";
import type { SkillGitHubStatus } from "@/types/skill-github";

/** The one thing worth knowing first about a skill that follows GitHub. */
export function gitHubState(status: SkillGitHubStatus): "problem" | "paused" | "update" | "linked" {
  if (status.problem !== null) return "problem";
  if (status.auto_publish_paused) return "paused";
  return status.update_available ? "update" : "linked";
}

/** That a skill follows GitHub, and whether something there waits for a person. */
export function SkillGitHubBadge({ status }: { status: SkillGitHubStatus }) {
  const t = useTranslations("skills.github");
  const state = gitHubState(status);
  return (
    <Badge variant={state === "linked" ? "outline" : "warning"} title={status.repository}>
      <BrandIcon name="github" mono className="size-3" />
      {t(`state.${state}`)}
    </Badge>
  );
}
