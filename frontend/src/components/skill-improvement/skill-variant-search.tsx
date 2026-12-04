"use client";
import { useTranslations } from "next-intl";
import { VariantSearchCard } from "@/components/improvement/variant-search";
import { useImprovement } from "@/hooks/use-improvements";
import type { SkillImprovement } from "@/types/skill-improvement";

/**
 * A skill attempt's search over the body: the agent search's card, saying which agent's
 * published version answered. Its variants' text and scores come from that agent alone;
 * the check after Changes measures every agent of the line.
 */
export function SkillVariantSearch({
  session,
  choosable,
}: {
  session: SkillImprovement;
  choosable: boolean;
}) {
  const t = useTranslations("skillImprovement.search");
  const actions = useImprovement({ skillId: session.skill_id }, session.id);
  const search = session.iterations.find(
    (round) => round.number === session.iteration,
  )?.variant_search;
  if (!search) return null;
  return (
    <VariantSearchCard
      search={search}
      kind="skill"
      choosable={choosable}
      choose={(id) => actions.chooseVariant.mutateAsync(id)}
      choosing={actions.chooseVariant.isPending}
    >
      <p className="text-muted-foreground text-xs">
        {search.agent_name === null
          ? t("agentHidden")
          : search.agent_version === null
            ? t("agentPending", { agent: search.agent_name })
            : t("agent", { agent: search.agent_name, version: search.agent_version })}
      </p>
    </VariantSearchCard>
  );
}
