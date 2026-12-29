"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { ChevronLeft, ChevronRight } from "lucide-react";

import { PersonFace } from "@/components/chat/person-face";
import { displayName } from "@/components/orgs/member-identity";
import { PresenceDot } from "@/components/presence/presence-dot";
import { useMembers } from "@/hooks/use-members";
import { usePermissions } from "@/hooks/use-permissions";
import { usePeoplePresence } from "@/hooks/use-presence";
import { useDirectRoom } from "@/hooks/use-room-activity";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import type { ChatPerson } from "@/types/conversation";
import { Perm } from "@/types/permissions";
import type { Room } from "@/types/room";

import { RowNews } from "./room-row";

/** People on one page of the list, so it stays under the rooms rather than over them. */
const PAGE = 10;

interface Colleague {
  person: ChatPerson;
  /** The conversation the reader already has with them. */
  room?: Room;
}

/**
 * Everybody the reader can write to alone, under their rooms: the ones they
 * talked with last first, then the rest of the organization by name. A press
 * opens the conversation, and begins it where there was none.
 */
export function DirectSection(props: {
  rooms: Room[];
  term: string;
  currentId: string | null;
  onOpen: (roomId: string) => void;
}) {
  const { can } = usePermissions();
  const orgId = useOrgStore((state) => state.activeOrgId);
  // Both are needed to begin one: seeing who there is, and opening a room for two.
  return orgId && can(Perm.roomsCreate) && can(Perm.membersView) ? (
    <Everybody {...props} orgId={orgId} />
  ) : (
    <People {...props} members={[]} />
  );
}

function Everybody({ orgId, ...props }: Parameters<typeof DirectSection>[0] & { orgId: string }) {
  const { members } = useMembers(orgId);
  const me = useAuthStore((state) => state.user?.id);
  return (
    <People
      {...props}
      members={members
        .filter((member) => member.user_id !== me)
        .map((member) => ({
          user_id: member.user_id,
          name: displayName(member),
          has_avatar: member.avatar_url !== null,
          avatar_color: member.avatar_color,
        }))}
    />
  );
}

function People({
  rooms,
  members,
  term,
  currentId,
  onOpen,
}: Parameters<typeof DirectSection>[0] & { members: ChatPerson[] }) {
  const t = useTranslations("rooms.direct");
  const ui = useTranslations("ui");
  const locale = useLocale();
  const direct = useDirectRoom();
  const [asked, setAsked] = useState({ term, page: 0 });
  const wanted = term.trim().toLocaleLowerCase();
  const known = new Map<string, Colleague>(members.map((person) => [person.user_id, { person }]));
  for (const room of rooms)
    if (room.direct) known.set(room.direct.user_id, { person: room.direct, room });
  if (known.size === 0) return null;
  // Only something said moves a person. A conversation nobody wrote in yet has no
  // `updated_at`, and unread is told by the row itself: by either, pressing a name
  // took it from under the pointer.
  const said = ({ room }: Colleague) => (room?.updated_at ? Date.parse(room.updated_at) : 0);
  const found = [...known.values()]
    .filter(({ person }) => person.name.toLocaleLowerCase().includes(wanted))
    .sort((a, b) => said(b) - said(a) || a.person.name.localeCompare(b.person.name, locale));
  const last = Math.max(0, Math.ceil(found.length / PAGE) - 1);
  // Another search starts from its first page; a shorter list keeps the page it still has.
  const page = asked.term === term ? Math.min(asked.page, last) : 0;
  const shown = found.slice(page * PAGE, (page + 1) * PAGE);
  const turn = (to: number) => setAsked({ term, page: to });
  return (
    <section aria-labelledby="direct-heading" className="pt-4">
      <h3
        id="direct-heading"
        className="flex min-h-9 items-center px-2 text-sm font-semibold max-md:text-base"
      >
        {t("heading")}
      </h3>
      {shown.length > 0 ? (
        <Rows
          shown={shown}
          currentId={currentId}
          pending={direct.isPending}
          onChoose={({ person, room }) =>
            room
              ? onOpen(room.id)
              : direct.mutate(person.user_id, { onSuccess: (made) => onOpen(made.id) })
          }
        />
      ) : (
        <p className="text-muted-foreground px-2 py-1 text-xs">{t("nobody")}</p>
      )}
      {last > 0 && (
        <div className="text-muted-foreground flex items-center gap-1 px-2 pt-1 text-xs">
          <span className="flex-1 tabular-nums">
            {t("range", {
              from: page * PAGE + 1,
              to: page * PAGE + shown.length,
              total: found.length,
            })}
          </span>
          <Turn label={ui("previousPage")} off={page === 0} onClick={() => turn(page - 1)}>
            <ChevronLeft className="size-4" aria-hidden />
          </Turn>
          <Turn label={ui("nextPage")} off={page === last} onClick={() => turn(page + 1)}>
            <ChevronRight className="size-4" aria-hidden />
          </Turn>
        </div>
      )}
    </section>
  );
}

function Rows({
  shown,
  currentId,
  pending,
  onChoose,
}: {
  shown: Colleague[];
  currentId: string | null;
  pending: boolean;
  onChoose: (colleague: Colleague) => void;
}) {
  // Asked for the page in view alone, however many people there are.
  const presence = usePeoplePresence(shown.map(({ person }) => person.user_id));
  return (
    <ul aria-labelledby="direct-heading" className="space-y-0.5">
      {shown.map((colleague) => {
        const { person, room } = colleague;
        const current = room !== undefined && room.id === currentId;
        return (
          <li key={person.user_id}>
            <button
              type="button"
              disabled={!room && pending}
              aria-current={current ? "page" : undefined}
              onClick={() => onChoose(colleague)}
              className={cn(
                "hover:bg-foreground/5 touch:min-h-11 flex min-h-9 w-full min-w-0 items-center gap-2 rounded-lg px-2 py-1 text-left text-sm transition-colors focus-visible:outline-2 focus-visible:outline-offset-[-2px] max-md:min-h-13 max-md:gap-3 max-md:text-base",
                current && "bg-accent hover:bg-accent font-medium",
                room && room.unread_count > 0 && !current && "font-semibold",
              )}
            >
              <span className="relative shrink-0">
                <PersonFace
                  person={person}
                  className="size-6 text-[9px] max-md:size-9 max-md:text-xs"
                />
                <PresenceDot presence={presence.get(person.user_id) ?? null} surface="sidebar" />
              </span>
              <span className="min-w-0 flex-1 truncate">{person.name}</span>
              {room && <RowNews room={room} current={current} />}
            </button>
          </li>
        );
      })}
    </ul>
  );
}

function Turn({
  label,
  off,
  onClick,
  children,
}: {
  label: string;
  off: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      disabled={off}
      onClick={onClick}
      className="hover:bg-foreground/5 hover:text-foreground touch-hit inline-flex size-7 items-center justify-center rounded-md focus-visible:outline-2 disabled:opacity-40"
    >
      {children}
    </button>
  );
}
