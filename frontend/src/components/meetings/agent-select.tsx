"use client";

import { useTranslations } from "next-intl";

import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui";
import { useAgents } from "@/hooks";

/** The select's value for "no agent picked": the organization's AgenticOS agent. */
const DEFAULT_AGENT = "default";

/** Which agent's bot joins; `null` is the organization's AgenticOS agent. */
export function AgentSelect({
  id,
  value,
  onChange,
  disabled,
}: {
  id: string;
  value: string | null;
  onChange: (agentId: string | null) => void;
  disabled?: boolean;
}) {
  const t = useTranslations("meetings");
  const { agents } = useAgents();

  return (
    <Select
      value={value ?? DEFAULT_AGENT}
      onValueChange={(next) => onChange(next === DEFAULT_AGENT ? null : next)}
      disabled={disabled}
    >
      <SelectTrigger id={id}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={DEFAULT_AGENT}>{t("defaultAgent")}</SelectItem>
        {agents.map((agent) => (
          <SelectItem key={agent.id} value={agent.id}>
            {agent.name}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
