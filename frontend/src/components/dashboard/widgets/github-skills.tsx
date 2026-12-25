"use client";

import Link from "next/link";
import { CircleCheck } from "lucide-react";
import { useTranslations } from "next-intl";

import { gitHubStates } from "@/components/skills/skill-github-badge";
import { useGitHubAttention } from "@/hooks/use-skill-github";
import { ROUTES } from "@/lib/constants";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmptyBody, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/**
 * The skills that follow GitHub and wait for somebody: an update to review, a check that
 * failed, automatic publishing that paused. Each leads to the skill's page, which offers
 * what this reader may do about it.
 */
export function GitHubSkillsWidget({ title, hint, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.github-skills");
  const tState = useTranslations("skills.github.state");
  const { skills, total, isLoading, error, refetch } = useGitHubAttention();

  return (
    <WidgetFrame title={title} hint={hint} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : skills.length === 0 ? (
        <WidgetEmptyBody
          icon={CircleCheck}
          title={t("empty.title")}
          description={t("empty.description")}
        />
      ) : (
        <>
          <ul className="divide-border divide-y text-sm">
            {skills.map((skill) => (
              <li key={skill.id} className="space-y-0.5 py-2">
                <Link href={ROUTES.SKILL_DETAIL(skill.id)} className="block truncate font-medium">
                  {skill.name}
                </Link>
                <span className="text-muted-foreground block truncate text-xs">
                  {gitHubStates(skill.github)
                    .map((state) => tState(state))
                    .join(" · ")}
                </span>
              </li>
            ))}
          </ul>
          {total > skills.length && (
            <p className="text-muted-foreground pt-2 text-xs">
              {t("more", { count: total - skills.length })}
            </p>
          )}
        </>
      )}
    </WidgetFrame>
  );
}
