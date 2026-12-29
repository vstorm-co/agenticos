"use client";

import { useTranslations } from "next-intl";

import { gitHubStates } from "@/components/skills/skill-github-badge";
import { useGitHubAttention } from "@/hooks/use-skill-github";
import { ROUTES } from "@/lib/constants";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { GitBranch } from "lucide-react";
import { CardRows } from "../primitives/card-rows";
import { Tile } from "../primitives/status-list";
import type { DashboardWidgetProps } from "./types";

/**
 * The skills that follow GitHub and wait for somebody: an update to review, a check that
 * failed, automatic publishing that paused. Each leads to the skill's page, which offers
 * what this reader may do about it.
 */
export function GitHubSkillsWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.github-skills");
  const tState = useTranslations("skills.github.state");
  const { skills, total, isLoading, error, refetch } = useGitHubAttention();

  return (
    <WidgetFrame
      title={title}
      seeAll={seeAll}
      seeAllLabel={t("all")}
      suffix={total > skills.length ? total : null}
      options={options}
    >
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : skills.length === 0 ? (
        <WidgetEmpty widget="github-skills" />
      ) : (
        <CardRows
          rows={skills.map((skill) => ({
            id: skill.id,
            mark: (
              <Tile>
                <GitBranch aria-hidden />
              </Tile>
            ),
            title: skill.name,
            sub: gitHubStates(skill.github)
              .map((state) => tState(state))
              .join(" · "),
            href: ROUTES.SKILL_DETAIL(skill.id),
          }))}
        />
      )}
    </WidgetFrame>
  );
}
