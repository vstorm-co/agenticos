"use client";

import { useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useTranslations } from "next-intl";
import { Hash, Lock, MoreHorizontal, Plus } from "lucide-react";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { PersonFace } from "@/components/chat/person-face";
import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui";
import { useRoomMembers } from "@/hooks/use-rooms";
import type { ChatPerson } from "@/types";
import type { Agent } from "@/types/agents";
import type { Room } from "@/types/room";

import { RoomMembersDialog } from "./room-members-dialog";
import { RoomSettingsDialog } from "./room-settings-dialog";

/** Faces of the room's people before the rest of them are left to the count. */
const PEOPLE_SHOWN = 4;
const AGENTS_SHOWN = 3;

/**
 * The top of an open room (#3902): its name, what it is for, who is in it -
 * people and the agents that answered there - and a way to ask one more agent.
 *
 * `present` is who has the room open now, marked with a dot. `onAddAgent` starts
 * an `@` in the composer, since an agent answers in a room when it is named;
 * absent where the reader cannot write.
 */
export function RoomHeader({
  room,
  present,
  agents,
  onAddAgent,
  phoneBar,
}: {
  room: Room;
  present: ChatPerson[];
  agents: Agent[];
  onAddAgent?: () => void;
  phoneBar?: HTMLElement | null;
}) {
  const t = useTranslations("rooms");
  const { members } = useRoomMembers(room.id);
  const [dialog, setDialog] = useState<"members" | "settings" | null>(null);
  const close = () => setDialog(null);
  const here = new Set(present.map((person) => person.user_id));

  const actions = (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            size="sm"
            aria-label={t("options", { name: room.name })}
            className="text-muted-foreground size-8 shrink-0 p-0"
          >
            <MoreHorizontal className="size-4" aria-hidden />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-max min-w-40">
          {phoneBar && onAddAgent && (
            <DropdownMenuItem onSelect={() => onAddAgent()}>
              {t("header.addAgent")}
            </DropdownMenuItem>
          )}
          <DropdownMenuItem onSelect={() => setDialog("members")}>{t("members")}</DropdownMenuItem>
          {room.my_role === "owner" && (
            <DropdownMenuItem onSelect={() => setDialog("settings")}>
              {t("settings")}
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      {dialog === "members" && <RoomMembersDialog room={room} open onOpenChange={close} />}
      {dialog === "settings" && <RoomSettingsDialog room={room} open onOpenChange={close} />}
    </>
  );
  if (phoneBar) return createPortal(actions, phoneBar);

  return (
    <header className="border-border flex shrink-0 items-center gap-3 border-b px-4 py-2.5">
      {room.visibility === "private" ? (
        <Lock role="img" aria-label={t("private")} className="text-muted-foreground size-4" />
      ) : (
        <Hash className="text-muted-foreground size-4 shrink-0" aria-hidden />
      )}
      <div className="min-w-0 flex-1">
        <h1 className="truncate text-sm font-semibold">{room.name}</h1>
        <p className="text-muted-foreground flex min-w-0 gap-1.5 text-xs">
          {room.description && (
            <>
              <span className="truncate" title={room.description}>
                {room.description}
              </span>
              <span aria-hidden>·</span>
            </>
          )}
          <span className="shrink-0">
            {t("header.counts", { people: room.member_count, agents: agents.length })}
          </span>
        </p>
      </div>
      <button
        type="button"
        onClick={() => setDialog("members")}
        aria-label={t("membersOf", { name: room.name })}
        className="hover:bg-muted/60 hidden shrink-0 items-center gap-1 rounded-full p-1 transition-colors focus-visible:ring-2 focus-visible:outline-none sm:flex"
      >
        {/* Side by side rather than stacked: pale faces overlapping read as one blur. */}
        {members.slice(0, PEOPLE_SHOWN).map(({ person }) => (
          <Face key={person.user_id}>
            <PersonFace person={person} className="h-full w-full text-[9px]" />
            {here.has(person.user_id) && (
              <span
                data-here
                className="bg-success ring-background absolute -right-px -bottom-px size-2 rounded-full ring-2"
              />
            )}
          </Face>
        ))}
        {agents.length > 0 && <span className="bg-border mx-1 h-4 w-px" aria-hidden />}
        {agents.slice(0, AGENTS_SHOWN).map((agent) => (
          <Face key={agent.id}>
            <AgentAvatar
              agentId={agent.id}
              slug={agent.slug}
              hasAvatar={agent.has_avatar}
              colorSlot={agent.avatar_color}
              size="sm"
              className="h-full w-full border-0"
            />
          </Face>
        ))}
      </button>
      {onAddAgent && (
        <Button variant="outline" size="sm" onClick={onAddAgent} className="shrink-0 gap-1.5">
          <Plus className="size-3.5" aria-hidden />
          {/* Only the plus on a phone, the words still said to a screen reader. */}
          <span className="sr-only sm:not-sr-only">{t("header.addAgent")}</span>
        </Button>
      )}
      {actions}
    </header>
  );
}

function Face({ children }: { children: ReactNode }) {
  return (
    <span data-room-face className="relative flex size-7 items-center justify-center rounded-full">
      {children}
    </span>
  );
}
