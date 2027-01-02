"use client";

import { useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { greetingKey } from "@/components/chat/chat-empty-state";
import { useAgents } from "@/hooks/use-agents";
import { useLocalClock } from "@/hooks/use-local-clock";
import { useAuthStore } from "@/stores/auth-store";

/** An empty Quick Ask, the way an empty chat opens: who answers, and a word of welcome. */
export function QuickAskGreeting({ agentId }: { agentId: string | null }) {
  const t = useTranslations("chat.empty");
  const { agents } = useAgents();
  const agent = agents.find((one) => one.id === agentId);
  const firstName = useAuthStore((s) => s.user?.full_name?.trim().split(/\s+/)[0]);
  const hour = useLocalClock()?.getHours() ?? null;
  return (
    <div className="flex shrink-0 flex-col items-center gap-2 px-6 pt-2 pb-5 text-center">
      <span className="size-14">
        {agent && (
          <AgentAvatar
            agentId={agent.id}
            slug={agent.slug}
            hasAvatar={agent.has_avatar}
            colorSlot={agent.avatar_color}
            size="lg"
            alive
          />
        )}
      </span>
      <p className="text-foreground text-base font-medium tracking-tight">
        {hour === null
          ? "\u00a0"
          : firstName
            ? t(greetingKey(hour), { name: firstName })
            : t("greetingAnonymous")}
      </p>
    </div>
  );
}
