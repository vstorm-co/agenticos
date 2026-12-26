"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { BookOpen } from "lucide-react";

import { AddToAgent } from "@/components/agents/add-to-agent";
import { Badge, Button } from "@/components/ui";
import { useSkill, useSkills } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import type { Skill } from "@/types/providers";
import { ResultCard, ResultFooter, ResultHeader, ResultMark } from "./result-card";
import { ResultGate } from "./result-gate";
import { skillSteps } from "./skill-steps";
import { UsedBy } from "./used-by";

/** A skill the turn wrote: its first steps, and which agents follow it. */
export function SkillResult({ id, title }: { id: string; title: string | null }) {
  const { skill, isLoading, error, refetch } = useSkill(id);
  return (
    <ResultGate
      data={skill}
      isLoading={isLoading}
      error={error}
      retry={refetch}
      title={title}
      href={ROUTES.SKILL_DETAIL(id)}
    >
      {(loaded) => <SkillCard skill={loaded} />}
    </ResultGate>
  );
}

function SkillCard({ skill }: { skill: Skill }) {
  const t = useTranslations("chat.resultCards");
  // Only the listing says who uses a skill.
  const { skills } = useSkills({ search: skill.name });
  const usedBy = skills.find((candidate) => candidate.id === skill.id)?.used_by;
  const steps = skillSteps(skill.content);
  return (
    <ResultCard label={skill.name}>
      <ResultHeader
        mark={<ResultMark icon={BookOpen} />}
        title={skill.name}
        subtitle={skill.description}
        action={<Badge variant="secondary">{t("skill.version", { version: skill.version })}</Badge>}
      />
      {steps.length > 0 && (
        <ol className="bg-muted/50 mx-4 mb-4 space-y-1.5 rounded-xl px-3.5 py-3 text-[13px] leading-5">
          {steps.map((step, index) => (
            <li key={index} className="flex min-w-0 gap-2.5">
              <span className="text-muted-foreground tabular-nums" aria-hidden>
                {index + 1}
              </span>
              <span className="line-clamp-2 min-w-0">{step}</span>
            </li>
          ))}
        </ol>
      )}
      <ResultFooter>
        <span className="min-w-0 flex-1 max-sm:basis-full">
          {usedBy && <UsedBy agents={usedBy} />}
        </span>
        <AddToAgent
          resource={{ kind: "skill", id: skill.id }}
          name={skill.name}
          has={usedBy?.map((agent) => agent.id)}
        />
        <Button asChild size="sm" variant="secondary">
          <Link href={ROUTES.SKILL_DETAIL(skill.id)}>{t("skill.open")}</Link>
        </Button>
      </ResultFooter>
    </ResultCard>
  );
}
