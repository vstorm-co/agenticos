"use client";

import { useLocale, useTranslations } from "next-intl";

import { PersonFace } from "@/components/chat/person-face";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui";
import { useRoomActivity } from "@/hooks/use-room-activity";
import { useRoomMembers } from "@/hooks/use-rooms";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import type { ChatMessage, ChatPerson } from "@/types";
import type { RoomReader } from "@/types/room-activity";

const FACES = 5;

/** How many readers the room's activity names; past that, who has not read is not known. */
const LISTED = 200;

/**
 * Under which message each reader's face stands: the last one they have seen.
 *
 * Not under their own words, which they need no face to have read.
 */
export function readersByMessage(
  messages: readonly ChatMessage[],
  readers: readonly RoomReader[],
): Map<string, RoomReader[]> {
  const under = new Map<string, RoomReader[]>();
  for (const reader of readers) {
    const until = Date.parse(reader.read_at);
    const last = messages.findLast((message) => message.timestamp.getTime() <= until);
    if (!last || last.sender?.user_id === reader.user_id) continue;
    under.set(last.id, [...(under.get(last.id) ?? []), reader]);
  }
  return under;
}

/** The people who have read the room up to here. A press says who, and when. */
export function ReadFaces({ readers, onOpen }: { readers: RoomReader[]; onOpen: () => void }) {
  const t = useTranslations("rooms.readers");
  const names = readers.map((reader) => reader.name).join(", ");
  return (
    // Beside the message where there is room beside it, rather than on a line of its own.
    <div className="pointer-events-none relative -mt-1 flex justify-end pb-1 @5xl/chat:-mt-6">
      <button
        type="button"
        onClick={onOpen}
        aria-label={t("by", { names })}
        title={t("by", { names })}
        className="hover:bg-control focus-visible:ring-ring touch:min-h-8 pointer-events-auto flex items-center rounded-full p-0.5 focus-visible:ring-2 focus-visible:outline-none"
      >
        <span className="flex -space-x-1">
          {readers.slice(0, FACES).map((reader) => (
            <PersonFace
              key={reader.user_id}
              person={reader}
              className="ring-background size-4 text-[7px] ring-1"
            />
          ))}
        </span>
        {readers.length > FACES && (
          <span className="text-muted-foreground ps-1 text-[11px] tabular-nums">
            +{readers.length - FACES}
          </span>
        )}
      </button>
    </div>
  );
}

/** Who in the room has read a message, with when they last read, and who has not yet. */
export function ReadersDialog({
  roomId,
  writtenAt,
  authorId,
  myId,
  onClose,
}: {
  roomId: string;
  writtenAt: number;
  authorId?: string;
  myId?: string;
  onClose: () => void;
}) {
  const t = useTranslations("rooms.readers");
  const locale = useLocale();
  const { readers } = useRoomActivity(roomId);
  const { members } = useRoomMembers(roomId);
  const read = readers.filter(
    (reader) => reader.user_id !== authorId && Date.parse(reader.read_at) >= writtenAt,
  );
  const seen = new Set([...read.map((reader) => reader.user_id), authorId, myId]);
  const waiting =
    readers.length < LISTED
      ? members.map(({ person }) => person).filter((one) => !seen.has(one.user_id))
      : [];
  const when = (at: string) =>
    new Date(at).toLocaleString(locale, { dateStyle: "medium", timeStyle: "short" });
  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent className={cn(DIALOG_COLUMN, DIALOG_CONFIRM)}>
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription>{t("hint")}</DialogDescription>
        </DialogHeader>
        <div className={cn(DIALOG_BODY, "space-y-4 pb-2")}>
          <People label={t("read", { count: read.length })} people={read}>
            {(reader) => t("lastRead", { when: when(reader.read_at) })}
          </People>
          <People label={t("waiting", { count: waiting.length })} people={waiting} />
        </div>
      </DialogContent>
    </Dialog>
  );
}

function People<Person extends ChatPerson>({
  label,
  people,
  children,
}: {
  label: string;
  people: Person[];
  children?: (person: Person) => string;
}) {
  if (people.length === 0) return null;
  return (
    <section aria-label={label}>
      <h3 className="text-muted-foreground text-xs font-medium">{label}</h3>
      <ul>
        {people.map((person) => (
          <li key={person.user_id} className="flex min-h-11 items-center gap-2.5">
            <PersonFace person={person} className="size-7 text-[10px]" />
            <span className="min-w-0">
              <span className="block truncate text-sm">{person.name}</span>
              {children && (
                <span className="text-muted-foreground block text-xs">{children(person)}</span>
              )}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
