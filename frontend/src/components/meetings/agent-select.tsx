"use client";

import { useTranslations } from "next-intl";

import { AgentSelect as AgentCombobox } from "@/components/agents/agent-select";
import { useAgents } from "@/hooks";

/**
 * Which agent's bot joins; `null` is the organization's AgenticOS agent, the starter it
 * shipped with, which the list shows under its own name and avatar. Only a published
 * agent can send one, so a draft is not offered, unless it is the one already chosen.
 */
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
  const { agents, isLoading } = useAgents();
  const starter = agents.find((agent) => agent.is_starter);
  const offered = agents.filter(
    (agent) => agent.current_version_id !== null || agent.id === value || agent === starter,
  );

  return (
    <AgentCombobox
      id={id}
      agents={offered}
      value={value ?? starter?.id ?? ""}
      onChange={(next) => onChange(next === starter?.id ? null : next)}
      placeholder={t("defaultAgent")}
      loading={isLoading}
      disabled={disabled}
    />
  );
}
