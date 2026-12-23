"use client";

import { useTranslations } from "next-intl";
import { ArrowRight } from "lucide-react";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import type { Agent } from "@/types/agents";

/**
 * Who in the room has the work now and who takes over after them. Its steps are
 * read in the thread it answers in, and the composer's own button stops it.
 */
export function RoomWorkBar({
  holder,
  next,
}: {
  holder: Agent;
  /** Agents asked in the same message that have not answered yet, in order. */
  next: Agent[];
}) {
  const t = useTranslations("rooms.work");
  return (
    <section
      aria-label={t("heading")}
      className="bg-background flex items-center gap-2 px-3 py-2 text-sm"
    >
      <Face agent={holder} />
      <span className="min-w-0 truncate">{t("works", { name: holder.name })}</span>
      {next.length > 0 && (
        <span className="text-muted-foreground flex min-w-0 items-center gap-1.5 text-xs">
          <ArrowRight className="size-3.5 shrink-0" aria-hidden />
          <span className="sr-only">{t("then")}</span>
          {next.map((agent) => (
            <Face key={agent.id} agent={agent} />
          ))}
          <span className="truncate">{next.map((agent) => agent.name).join(", ")}</span>
        </span>
      )}
    </section>
  );
}

function Face({ agent }: { agent: Agent }) {
  return (
    <AgentAvatar
      agentId={agent.id}
      slug={agent.slug}
      hasAvatar={agent.has_avatar}
      colorSlot={agent.avatar_color}
      size="sm"
      className="size-5 shrink-0 border-0"
    />
  );
}
