"use client";

import { SkillCard } from "./skill-card";
import { useSkillFindingActions } from "./skills-review";
import { useRowFindings } from "@/hooks/use-housekeeping-findings";
import type { SkillSummary } from "@/types/providers";

const SKILL_TYPES = ["skill"] as const;

/**
 * Skills as cards, in the grid every layout of the Skills page draws. A skill
 * housekeeping suggests reviewing says why on its card, as on every other tab.
 */
export function SkillGrid({
  skills,
  onOpen,
}: {
  skills: SkillSummary[];
  onOpen: (id: string) => void;
}) {
  const findingFor = useRowFindings(SKILL_TYPES);
  const { actionsFor, dialogs } = useSkillFindingActions();
  return (
    <>
      <div className="phone-catalog rise-in grid grid-cols-1 items-stretch gap-3 md:grid-cols-2 xl:grid-cols-3">
        {skills.map((skill) => {
          const finding = findingFor("skill", { ...skill, is_active: true });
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
