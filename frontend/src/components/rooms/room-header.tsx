"use client";

import { useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useTranslations } from "next-intl";
import {
  Bell,
  BellOff,
  ChevronDown,
  PanelRight,
  Phone,
  Search,
  Settings2,
  UsersRound,
} from "lucide-react";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { useRequiredChatWorkspace } from "@/components/chat/chat-workspace-context";
import { PersonFace } from "@/components/chat/person-face";
import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui";
import { useRoomMembers, useRoomActions } from "@/hooks/use-rooms";
import { cn } from "@/lib/utils";
import { useRoomActivity } from "@/hooks/use-room-activity";
import { useRoomCallStore } from "@/stores/room-call-store";
import type { ChatPerson } from "@/types";
import type { Agent } from "@/types/agents";
import type { Room } from "@/types/room";

import { RoomCallButton, useJoinRoomCall } from "./room-call-button";
import { RoomIcon } from "./room-icon";
import { RoomPanelButton } from "./room-keeps";
import { RoomMembersDialog } from "./room-members-dialog";
import { RoomSearchDialog } from "./room-search-dialog";
import { RoomSettingsDialog } from "./room-settings-dialog";

/** Faces of the room's people before the rest of them are left to the count. */
const PEOPLE_SHOWN = 3;
const AGENTS_SHOWN = 1;

/**
 * The top of an open room (#3902): its name, what it is for, who is in it -
 * people and the agents that answered there.
 *
 * `present` is who has the room open now, marked with a dot. A desk shows each
 * control as itself; a phone keeps them behind the room's name.
 */
export function RoomHeader({
  room,
  present,
  agents,
  phoneBar,
}: {
  room: Room;
  present: ChatPerson[];
  agents: Agent[];
  phoneBar?: HTMLElement | null;
}) {
  const t = useTranslations("rooms");
  const { members } = useRoomMembers(room.id);
  const workspace = useRequiredChatWorkspace();
  const { mute } = useRoomActions();
  const [dialog, setDialog] = useState<"members" | "settings" | "search" | null>(null);
  const close = () => setDialog(null);
  const here = new Set(present.map((person) => person.user_id));

  const toggleMute = () => mute.mutate({ roomId: room.id, muted: !room.muted });
  const muteLabel = t(room.muted ? "unmute" : "mute");
  const counts = t("header.counts", { people: room.member_count, agents: agents.length });
  const joinCall = useJoinRoomCall(room);
  const inCall = useRoomCallStore((state) => state.room?.id === room.id);
  const talking = useRoomActivity(room.id).call !== null;
  const visibility = <RoomIcon room={room} className="size-4" />;
  const dialogs = (
    <>
      {dialog === "members" && <RoomMembersDialog room={room} open onOpenChange={close} />}
      {dialog === "search" && <RoomSearchDialog room={room} onClose={close} />}
      {dialog === "settings" && <RoomSettingsDialog room={room} open onOpenChange={close} />}
    </>
  );
  const phoneActions = (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            aria-label={t("options", { name: room.name })}
            className="active:bg-accent focus-visible:ring-ring pointer-events-auto flex h-11 max-w-full min-w-0 items-center gap-2 rounded-xl px-1.5 focus-visible:ring-2 focus-visible:outline-none"
          >
            <span className="text-muted-foreground hidden min-[375px]:block">{visibility}</span>
            <span className="min-w-0">
              <span className="block truncate text-sm font-semibold">{room.name}</span>
              <span className="text-muted-foreground block truncate text-xs">{counts}</span>
            </span>
            <ChevronDown className="text-muted-foreground size-3.5 shrink-0" aria-hidden />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent
          data-phone-actions
          align="center"
          className="w-max max-w-[min(20rem,90vw)] min-w-44 max-md:[&_[role=menuitem]]:min-h-11"
        >
          <div className="border-border mb-1 space-y-0.5 border-b px-3 py-2 text-sm wrap-anywhere">
            <p className="flex items-center gap-2 font-medium">
              {visibility}
              {room.name}
            </p>
            {room.description && (
              <p className="text-muted-foreground text-xs leading-relaxed">{room.description}</p>
            )}
          </div>
          {!inCall && !talking && !room.is_archived && (
            <DropdownMenuItem onSelect={joinCall}>
              <Phone aria-hidden />
              {t("call.start")}
            </DropdownMenuItem>
          )}
          <DropdownMenuItem onSelect={() => workspace.openPanel("tasks")}>
            <PanelRight aria-hidden />
            {t("keeps.panel")}
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => setDialog("search")}>
            <Search aria-hidden />
            {t("search.hint")}
          </DropdownMenuItem>
          {!room.direct && (
            <DropdownMenuItem onSelect={() => setDialog("members")}>
              <UsersRound aria-hidden />
              {t("members")}
            </DropdownMenuItem>
          )}
          <DropdownMenuItem onSelect={toggleMute}>
            {room.muted ? <Bell aria-hidden /> : <BellOff aria-hidden />}
            {muteLabel}
          </DropdownMenuItem>
          {room.my_role === "owner" && (
            <DropdownMenuItem onSelect={() => setDialog("settings")}>
              <Settings2 aria-hidden />
              {t("settings")}
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      {dialogs}
    </>
  );
  if (phoneBar) return createPortal(phoneActions, phoneBar);

  return (
    <header className="border-border flex min-h-14 min-w-0 shrink-0 items-center gap-1 border-b px-3 py-2 sm:px-6">
      <div className="min-w-0 flex-1 pe-3">
        <div className="flex min-w-0 items-center gap-2">
          <span className="text-muted-foreground shrink-0">{visibility}</span>
          <h1 className="truncate text-base font-semibold" title={room.name}>
            {room.name}
          </h1>
          <Button
            variant="ghost"
            size="sm"
            aria-label={muteLabel}
            title={muteLabel}
            onClick={toggleMute}
            className="text-muted-foreground touch-hit size-7 shrink-0 p-0"
          >
            {room.muted ? (
              <BellOff className="size-3.5" aria-hidden />
            ) : (
              <Bell className="size-3.5" aria-hidden />
            )}
          </Button>
        </div>
        {(room.direct || room.description) && (
          <p
            className="text-muted-foreground truncate text-xs"
            title={room.description ?? undefined}
          >
            {room.direct ? t("direct.between") : room.description}
          </p>
        )}
      </div>
      {!room.is_archived && <RoomCallButton room={room} />}
      <Button
        variant="ghost"
        size="sm"
        aria-label={t("search.hint")}
        title={t("search.hint")}
        onClick={() => setDialog("search")}
        className="text-muted-foreground size-9 shrink-0 p-0"
      >
        <Search className="size-4" aria-hidden />
      </Button>
      {!room.direct && (
        <button
          type="button"
          onClick={() => setDialog("members")}
          aria-label={t("membersOf", { name: room.name })}
          title={counts}
          className="hover:bg-control text-muted-foreground flex h-9 shrink-0 items-center gap-2 rounded-full px-2 text-xs tabular-nums transition-colors focus-visible:ring-2 focus-visible:outline-none"
        >
          <span className="hidden items-center -space-x-1 empty:hidden @md/chat:flex">
            {/* Whoever is here now stands in front, so the few faces shown say something. */}
            {[...members]
              .sort(
                (a, b) => Number(here.has(b.person.user_id)) - Number(here.has(a.person.user_id)),
              )
              .slice(0, PEOPLE_SHOWN)
              .map(({ person }) => (
                <Face key={person.user_id}>
                  <PersonFace person={person} className="h-full w-full text-[8px]" />
                  {here.has(person.user_id) && (
                    <span
                      data-here
                      className="bg-success ring-background absolute -right-px -bottom-px size-2 rounded-full ring-2"
                    />
                  )}
                </Face>
              ))}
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
          </span>
          <UsersRound
            className={cn("size-4", members.length > 0 && "@md/chat:hidden")}
            aria-hidden
          />
          <span aria-hidden>{room.member_count + agents.length}</span>
        </button>
      )}
      <RoomPanelButton room={room} />
      {room.my_role === "owner" && (
        <Button
          variant="ghost"
          size="sm"
          aria-label={t("settings")}
          title={t("settings")}
          onClick={() => setDialog("settings")}
          className="text-muted-foreground size-9 shrink-0 p-0"
        >
          <Settings2 className="size-4" aria-hidden />
        </Button>
      )}
      {dialogs}
    </header>
  );
}

function Face({ children }: { children: ReactNode }) {
  return (
    <span
      data-room-face
      className="ring-background relative flex size-6 items-center justify-center rounded-full ring-2"
    >
      {children}
    </span>
  );
}
