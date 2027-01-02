"use client";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { Skeleton } from "@/components/ui";
import type { AvatarMood } from "@/components/ui/avatar-face";
import { useAgents } from "@/hooks/use-agents";
import { cn } from "@/lib/utils";

/**
 * An agent's picture from its id alone, for a card whose rows name an agent by
 * id - an approval, a failure, a usage row - and nothing else about it.
 *
 * The handle the face is drawn from, and whether a picture was uploaded, come
 * from the agents list the dashboard already holds, so a card asks for nothing
 * more. Until that list is here its place is held by a placeholder: a face guessed
 * from the id has another colour than the agent's own. An agent the reader can no longer see still gets a face, drawn from its
 * id, rather than a gap in the row.
 */
export function AgentFace({
  agentId,
  mood,
  className,
}: {
  agentId: string;
  /** What its run is doing, where the row is about one: see `AvatarFace`'s `mood`. */
  mood?: AvatarMood;
  className?: string;
}) {
  const { agents, isLoading } = useAgents();
  const agent = agents.find((candidate) => candidate.id === agentId);
  if (!agent && isLoading)
    return <Skeleton className={cn("size-6 shrink-0 rounded-full", className)} />;
  return (
    <AgentAvatar
      agentId={agentId}
      slug={agent?.slug ?? agentId}
      hasAvatar={agent?.has_avatar ?? false}
      colorSlot={agent?.avatar_color}
      size="sm"
      mood={mood}
      className={className}
    />
  );
}
