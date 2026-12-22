"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Plus } from "lucide-react";

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui";
import { MemberIdentity } from "@/components/orgs/member-identity";
import { Input } from "@/components/ui";
import { useMembers } from "@/hooks/use-members";
import { usePermissions } from "@/hooks/use-permissions";
import { useDirectRoom } from "@/hooks/use-room-activity";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import { Perm } from "@/types/permissions";
import type { Room } from "@/types/room";

import { RoomRow } from "./room-row";

/** The reader's conversations with one colleague each, newest news first, under their rooms. */
export function DirectSection({
  rooms,
  currentId,
  onOpen,
}: {
  rooms: Room[];
  currentId: string | null;
  onOpen: (roomId: string) => void;
}) {
  const t = useTranslations("rooms.direct");
  const { can } = usePermissions();
  const [choosing, setChoosing] = useState(false);
  const mayStart = can(Perm.roomsCreate) && can(Perm.membersView);
  if (rooms.length === 0 && !mayStart) return null;
  const sorted = [...rooms].sort((a, b) => Number(b.unread_count > 0) - Number(a.unread_count > 0));
  return (
    <section aria-labelledby="direct-heading" className="pt-3">
      <div className="flex min-h-9 items-center">
        <h3 id="direct-heading" className="flex-1 px-2 text-sm font-semibold">
          {t("heading")}
        </h3>
        {mayStart && (
          <button
            type="button"
            aria-label={t("new")}
            title={t("new")}
            onClick={() => setChoosing(true)}
            className="text-muted-foreground hover:text-foreground hover:bg-muted/60 touch-hit inline-flex size-7 items-center justify-center rounded-md focus-visible:outline-2"
          >
            <Plus className="size-3.5" aria-hidden />
          </button>
        )}
      </div>
      {sorted.length > 0 ? (
        <ul aria-labelledby="direct-heading" className="space-y-0.5">
          {sorted.map((room) => (
            <RoomRow
              key={room.id}
              room={room}
              current={room.id === currentId}
              onOpen={() => onOpen(room.id)}
            />
          ))}
        </ul>
      ) : (
        <p className="text-muted-foreground px-2 py-1 text-xs">{t("none")}</p>
      )}
      {choosing && <ChooseColleague onClose={() => setChoosing(false)} onOpen={onOpen} />}
    </section>
  );
}

function ChooseColleague({
  onClose,
  onOpen,
}: {
  onClose: () => void;
  onOpen: (roomId: string) => void;
}) {
  const t = useTranslations("rooms.direct");
  const me = useAuthStore((state) => state.user?.id);
  const orgId = useOrgStore((state) => state.activeOrgId);
  const { members } = useMembers(orgId ?? "");
  const direct = useDirectRoom();
  const [term, setTerm] = useState("");
  const wanted = term.trim().toLocaleLowerCase();
  const found = members.filter(
    (member) =>
      member.user_id !== me &&
      `${member.full_name ?? ""} ${member.email}`.toLocaleLowerCase().includes(wanted),
  );
  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent className={cn(DIALOG_COLUMN, DIALOG_CONFIRM)}>
        <DialogHeader>
          <DialogTitle>{t("new")}</DialogTitle>
          <DialogDescription>{t("hint")}</DialogDescription>
        </DialogHeader>
        <Input
          type="search"
          value={term}
          aria-label={t("find")}
          placeholder={t("find")}
          onChange={(event) => setTerm(event.target.value)}
        />
        <ul className={DIALOG_BODY}>
          {found.map((member) => (
            <li key={member.user_id}>
              <button
                type="button"
                disabled={direct.isPending}
                onClick={() =>
                  direct.mutate(member.user_id, {
                    onSuccess: (room) => {
                      onClose();
                      onOpen(room.id);
                    },
                  })
                }
                className="hover:bg-control focus-visible:ring-ring flex min-h-11 w-full items-center gap-2 rounded-lg px-2 py-1.5 text-start focus-visible:ring-2 focus-visible:outline-none"
              >
                <MemberIdentity member={member} />
              </button>
            </li>
          ))}
        </ul>
        {found.length === 0 && (
          <p className="text-muted-foreground pb-4 text-center text-sm">{t("nobody")}</p>
        )}
      </DialogContent>
    </Dialog>
  );
}
