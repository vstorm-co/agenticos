"use client";

import { UserPlus, X } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button, IconButton } from "@/components/ui";
import { useRoomActions } from "@/hooks/use-rooms";
import type { UnreachedPerson } from "@/types/chat";

/**
 * The people a message just named who are not in the room, offered to its owner,
 * who alone may add them. The message stays as it was sent either way.
 */
export function RoomMentionInvite({
  roomId,
  people,
  onDone,
}: {
  roomId: string;
  people: UnreachedPerson[];
  onDone: () => void;
}) {
  const t = useTranslations("rooms.mentionInvite");
  const tc = useTranslations("common");
  const { addMembers } = useRoomActions();
  return (
    <section
      aria-label={t("heading")}
      className="bg-card mb-2 flex items-center gap-3 rounded-xl border py-2 pr-2 pl-3 text-sm"
    >
      <UserPlus aria-hidden className="text-muted-foreground size-4 shrink-0" />
      <p role="status" className="min-w-0 flex-1 wrap-anywhere">
        {t("absent", {
          names: people.map((person) => person.name).join(", "),
          count: people.length,
        })}
      </p>
      <Button
        size="sm"
        disabled={addMembers.isPending}
        onClick={() =>
          addMembers.mutate(
            { roomId, userIds: people.map((person) => person.id) },
            { onSuccess: onDone },
          )
        }
      >
        {t("add")}
      </Button>
      <IconButton aria-label={tc("dismiss")} onClick={onDone}>
        <X className="size-4" />
      </IconButton>
    </section>
  );
}
