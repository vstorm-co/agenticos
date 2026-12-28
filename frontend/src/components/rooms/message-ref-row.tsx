"use client";

import Link from "next/link";
import { useLocale } from "next-intl";
import type { ReactNode } from "react";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { PersonFace } from "@/components/chat/person-face";
import { useAgents } from "@/hooks/use-agents";
import { roomHref } from "@/lib/room-links";
import type { RoomMessageRef } from "@/types/room-activity";

/** A line pointing at a message: who wrote it, what to read, when. Opens it in its place. */
export function MessageRefRow({
  roomId,
  of,
  text,
  note,
  onOpen,
  children,
}: {
  roomId: string;
  of: RoomMessageRef;
  text: string;
  /** Said after the time: who kept it, which file matched. */
  note?: string;
  onOpen?: () => void;
  /** What can be done with the row, beside it rather than inside its link. */
  children?: ReactNode;
}) {
  const locale = useLocale();
  const { agents } = useAgents({ includeArchived: true });
  const agent = agents.find((candidate) => candidate.id === of.agent_id);
  return (
    <li className="flex items-start gap-1">
      <Link
        href={roomHref(roomId, of.message_id)}
        onClick={onOpen}
        className="hover:bg-control focus-visible:ring-ring -ms-2 flex min-h-11 min-w-0 flex-1 items-start gap-2.5 rounded-lg px-2 py-2 focus-visible:ring-2 focus-visible:outline-none"
      >
        <span className="mt-0.5 size-6 shrink-0">
          {of.author ? (
            <PersonFace person={of.author} className="size-6 text-[9px]" />
          ) : (
            agent && (
              <AgentAvatar
                agentId={agent.id}
                slug={agent.slug}
                hasAvatar={agent.has_avatar}
                colorSlot={agent.avatar_color}
                size="sm"
                className="size-6 border-0"
              />
            )
          )}
        </span>
        <span className="min-w-0 flex-1">
          <span className="line-clamp-3 text-sm wrap-anywhere">{text}</span>
          <span className="text-muted-foreground block truncate text-xs">
            {[
              of.author?.name ?? agent?.name,
              new Date(of.written_at).toLocaleString(locale, {
                day: "numeric",
                month: "short",
                hour: "2-digit",
                minute: "2-digit",
              }),
              note,
            ]
              .filter(Boolean)
              .join(" · ")}
          </span>
        </span>
      </Link>
      {children}
    </li>
  );
}
