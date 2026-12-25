import { useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import type { AgentUsage } from "@/types/agents";

const FACES = 3;

/** The agents that already use a skill or a knowledge base: their faces, then how many. */
export function UsedBy({ agents }: { agents: AgentUsage[] }) {
  const t = useTranslations("chat.resultCards");
  if (agents.length === 0)
    return <span className="text-muted-foreground text-[13px]">{t("usedByNobody")}</span>;
  return (
    <span className="text-muted-foreground flex min-w-0 items-center gap-2 text-[13px]">
      <span className="flex shrink-0 -space-x-1.5">
        {agents.slice(0, FACES).map((agent) => (
          <AgentAvatar
            key={agent.id}
            agentId={agent.id}
            slug={agent.slug ?? agent.name}
            hasAvatar={agent.has_avatar}
            colorSlot={agent.avatar_color}
            size="sm"
            className="ring-card size-6 ring-2"
          />
        ))}
      </span>
      <span className="min-w-0 truncate" title={agents.map((agent) => agent.name).join(", ")}>
        {agents.length === 1
          ? t("usedByOne", { name: agents[0]?.name ?? "" })
          : t("usedBy", { count: agents.length })}
      </span>
    </span>
  );
}
