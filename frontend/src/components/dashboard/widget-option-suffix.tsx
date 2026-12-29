"use client";

import { useTranslations } from "next-intl";

import { useAgents, useMembers } from "@/hooks";
import type { WidgetOptions } from "@/lib/dashboard/layouts";
import { useOrgStore } from "@/stores";

/**
 * What a card is showing that the page around it is not, beside its title.
 *
 * A card pinned to ninety days under a page set to thirty is a number nobody
 * can reconcile unless it says so. One that follows the page says nothing.
 */
export function WidgetOptionSuffix({ options }: { options?: WidgetOptions }) {
  const t = useTranslations("dashboard");
  if (!options?.period && !options?.agentId && !options?.userId) return null;
  return (
    <span className="text-muted-foreground flex min-w-0 items-center gap-2 text-xs">
      {options.agentId ? <AgentName agentId={options.agentId} /> : null}
      {options.userId ? <PersonName userId={options.userId} /> : null}
      {options.period ? <span className="truncate">{t(`period.${options.period}`)}</span> : null}
    </span>
  );
}

function AgentName({ agentId }: { agentId: string }) {
  const t = useTranslations("dashboard");
  const { agents } = useAgents();
  const agent = agents.find((candidate) => candidate.id === agentId);
  // An agent this caller cannot list still narrows the card, and saying so is
  // better than showing an unnarrowed title over one agent's numbers.
  return <span className="truncate">{agent?.name ?? t("options.oneAgent")}</span>;
}

function PersonName({ userId }: { userId: string }) {
  const t = useTranslations("dashboard");
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const { members } = useMembers(activeOrgId ?? "");
  const member = members.find((candidate) => candidate.user_id === userId);
  return (
    <span className="truncate">{member?.full_name || member?.email || t("options.onePerson")}</span>
  );
}
