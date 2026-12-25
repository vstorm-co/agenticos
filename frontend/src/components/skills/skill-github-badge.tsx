"use client";

import { useTranslations } from "next-intl";

import { BrandIcon } from "@/components/icons/brand-icon";
import { Badge } from "@/components/ui";
import type { SkillGitHubStatus } from "@/types/skill-github";

/** Everything about a skill that follows GitHub that waits for a person, the first thing first. */
export function gitHubStates(status: SkillGitHubStatus) {
  const waits = {
    problem: status.problem !== null,
    paused: status.auto_publish_paused,
    update: status.update_available,
  };
  return (["problem", "paused", "update"] as const).filter((state) => waits[state]);
}

/** The one thing worth knowing first about a skill that follows GitHub. */
export function gitHubState(status: SkillGitHubStatus) {
  return gitHubStates(status)[0] ?? "linked";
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
