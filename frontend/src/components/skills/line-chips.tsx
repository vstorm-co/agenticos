"use client";

import { FilterChip } from "@/components/ui/filter-chip";
import { useTranslations } from "next-intl";

import type { SkillAgentUsage, SkillFork } from "@/types/skill-versions";
import { eachAgentOnce, isShown, type ShownAgents } from "./skill-lines";

/**
 * Which agents the page is about: everyone, main, the pinned ones, or one fork.
 *
 * Choosing a fork also points History and Edit at that fork's line. Agents bound only
 * in a draft follow no line, so they have a chip of their own and the lines add up
 * to everyone.
 */
export function LineChips({
  agents,
  forks,
  value,
  onChange,
}: {
  agents: SkillAgentUsage[];
  forks: SkillFork[];
  value: ShownAgents;
  onChange: (next: ShownAgents) => void;
}) {
  const t = useTranslations("skills.page");
  const count = (shown: ShownAgents) =>
    eachAgentOnce(agents.filter((usage) => isShown(usage, shown))).length;
  const choices: { value: ShownAgents; label: string }[] = [
    { value: "all", label: t("show.all", { count: eachAgentOnce(agents).length }) },
    { value: "main", label: t("show.main", { count: count("main") }) },
    { value: "pinned", label: t("show.pinned", { count: count("pinned") }) },
    ...forks.map((fork) => ({
      value: `fork:${fork.id}` as const,
      label: t("show.fork", { name: fork.name, count: count(`fork:${fork.id}`) }),
    })),
    ...(count("draft") > 0
      ? [{ value: "draft" as const, label: t("show.draft", { count: count("draft") }) }]
      : []),
  ];
  return (
    <div
      className="flex flex-wrap items-center gap-2"
      role="group"
      aria-label={t("show.label")}
      data-tour="skill-lines"
      data-view-switch
    >
      {choices.map((choice) => (
        <FilterChip
          key={choice.value}
          active={value === choice.value}
          onClick={() => onChange(choice.value)}
        >
          {choice.label}
        </FilterChip>
      ))}
    </div>
  );
}
