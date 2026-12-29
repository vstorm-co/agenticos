"use client";

import { useRoomsEnabled } from "@/hooks/use-organizations";
import { useTranslations } from "next-intl";
import { MessageCircle } from "lucide-react";

import { Button } from "@/components/ui";
import { useConsoleRouter } from "@/hooks/use-console-router";
import { usePermissions } from "@/hooks/use-permissions";
import { useDirectRoom } from "@/hooks/use-room-activity";
import { roomHref } from "@/lib/room-links";
import { useAuthStore } from "@/stores/auth-store";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import { Perm } from "@/types/permissions";

/** Opens the reader's own conversation with somebody, from their card or their row in a list. */
export function MessagePerson({ userId, inRow = false }: { userId: string; inRow?: boolean }) {
  const t = useTranslations("rooms.direct");
  const router = useConsoleRouter();
  const me = useAuthStore((state) => state.user?.id);
  const { can } = usePermissions();
  const roomsEnabled = useRoomsEnabled();
  const direct = useDirectRoom();
  if (!roomsEnabled || userId === me || !can(Perm.roomsCreate)) return null;
  return (
    <Button
      size="sm"
      variant={inRow ? "secondary" : "outline"}
      disabled={direct.isPending}
      className={inRow ? undefined : "touch:min-h-11 w-full"}
      onClick={() =>
        direct.mutate(userId, {
          onSuccess: (room) =>
            useUnsavedChangesStore.getState().leave(() => router.push(roomHref(room.id))),
        })
      }
    >
      {inRow ? null : <MessageCircle aria-hidden />}
      {t("write")}
    </Button>
  );
}
