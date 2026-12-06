"use client";
import { useTranslations } from "next-intl";
import { Label, NativeSelect } from "@/components/ui";
import type { SkillSearchAgent } from "@/types/skill-improvement";

/**
 * Which agent of the line answers a skill search's training questions. Every agent the
 * person may see is listed, most used first; one that cannot answer stays in the list,
 * disabled, with why. Agents they may not see are only counted. The server names one
 * whenever the line has any the person may see, so with none named there is none.
 */
export function SkillSearchAgentPicker({
  agents,
  value,
  onChange,
}: {
  agents: SkillSearchAgent[];
  value: string | null;
  onChange: (agentId: string) => void;
}) {
  const t = useTranslations("skillImprovement.start.search");
  const chosen = agents.find((agent) => agent.agent_id === value);
  return (
    <div className="space-y-1.5">
      <Label htmlFor="skill-search-agent">{t("agent")}</Label>
      {value === null ? (
        <p className="text-muted-foreground text-sm">{t("noAgents")}</p>
      ) : (
        <NativeSelect
          id="skill-search-agent"
          value={value}
          onChange={(event) => onChange(event.target.value)}
        >
          {agents.map((agent) => (
            <option key={agent.agent_id} value={agent.agent_id} disabled={!agent.available}>
              {agent.reason
                ? t("unavailable", { name: agent.name, reason: t(`reason.${agent.reason}`) })
                : t("option", {
                    name: agent.name,
                    uses: agent.uses,
                    questions: agent.train_questions,
                  })}
            </option>
          ))}
        </NativeSelect>
      )}
      <p className="text-muted-foreground text-xs">
        {chosen?.reason ? t(`reason.${chosen.reason}`) : t("agentHint")}
      </p>
    </div>
  );
}
