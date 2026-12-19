"use client";

import { useMemo, useState } from "react";
import { useTranslations } from "next-intl";

import { PersonFace } from "@/components/chat/person-face";
import { MemberPicker } from "@/components/orgs/member-picker";
import {
  Badge,
  Button,
  ConfirmDialog,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui";
import { usePermissions } from "@/hooks/use-permissions";
import { Perm } from "@/types/permissions";
import { useMembers } from "@/hooks/use-members";
import { useRoomActions, useRoomMembers } from "@/hooks/use-rooms";
import { DIALOG_FORM, DIALOG_SCROLL } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import type { Room } from "@/types/room";

/**
 * Who is in a room. Everybody in it sees the list and may leave; its owners also
 * put colleagues in and take people out. An owner leaving hands the room to
 * whoever joined first, which the confirmation says before it happens.
 */
export function RoomMembersDialog({
  room,
  open,
  onOpenChange,
}: {
  room: Room;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("rooms");
  const { can } = usePermissions();
  const mayInvite = can(Perm.membersView);
  const me = useAuthStore((state) => state.user?.id);
  const orgId = useOrgStore((state) => state.activeOrgId);
  const owner = room.my_role === "owner";
  const { members, error, refetch } = useRoomMembers(room.id);
  const retry = useTranslations("common");
  const { members: colleagues } = useMembers(owner && mayInvite ? (orgId ?? "") : "");
  const { addMembers, removeMember, leave } = useRoomActions();
  const [chosen, setChosen] = useState<string[]>([]);
  const [leaving, setLeaving] = useState(false);
  const inRoom = useMemo(() => new Set(members.map((member) => member.person.user_id)), [members]);
  const candidates = colleagues.filter((colleague) => !inRoom.has(colleague.user_id));
  const ignore = () => undefined;

  async function add() {
    await addMembers.mutateAsync({ roomId: room.id, userIds: chosen });
    setChosen([]);
  }

  async function confirmLeave() {
    await leave.mutateAsync(room.id);
    setLeaving(false);
    onOpenChange(false);
  }

  return (
    <>
      <Dialog open={open && !leaving} onOpenChange={onOpenChange}>
        <DialogContent className={cn(DIALOG_SCROLL, DIALOG_FORM)}>
          <DialogHeader>
            <DialogTitle>{t("membersOf", { name: room.name })}</DialogTitle>
            <DialogDescription>{t("membersHint")}</DialogDescription>
          </DialogHeader>
          {error && (
            <Button type="button" variant="outline" onClick={() => void refetch()}>
              {retry("error")} · {retry("retry")}
            </Button>
          )}
          {owner && mayInvite && !error && (
            <div className="flex gap-2 [&>button:first-child]:min-w-0 [&>button:first-child]:flex-1 [&>button:first-child]:justify-start">
              <MemberPicker
                members={candidates}
                selected={chosen}
                onToggle={(userId) =>
                  setChosen((current) =>
                    current.includes(userId)
                      ? current.filter((id) => id !== userId)
                      : [...current, userId],
                  )
                }
                label={(count) => (count === 0 ? t("choosePeople") : t("chosen", { count }))}
                scope={t("membersOf", { name: room.name })}
                disabled={candidates.length === 0}
              />
              <Button
                size="sm"
                disabled={chosen.length === 0 || addMembers.isPending}
                onClick={() => void add().catch(ignore)}
              >
                {t("add")}
              </Button>
            </div>
          )}
          <ul className="divide-border divide-y">
            {members.map(({ person, role }) => (
              <li key={person.user_id} className="flex items-center gap-3 py-2">
                <PersonFace person={person} className="size-7" />
                <span className="min-w-0 flex-1 truncate text-sm">{person.name}</span>
                {role === "owner" && <Badge variant="secondary">{t("owner")}</Badge>}
                {owner && person.user_id !== me && (
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={removeMember.isPending}
                    onClick={() =>
                      void removeMember
                        .mutateAsync({ roomId: room.id, userId: person.user_id })
                        .catch(ignore)
                    }
                  >
                    <span className="sr-only">{t("removePerson", { name: person.name })}</span>
                    <span aria-hidden>{t("remove")}</span>
                  </Button>
                )}
              </li>
            ))}
          </ul>
          <DialogFooter>
            <Button variant="outline" className="text-destructive" onClick={() => setLeaving(true)}>
              {t("leave")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <ConfirmDialog
        open={leaving}
        onOpenChange={setLeaving}
        title={t("leaveTitle", { name: room.name })}
        description={owner ? t("leaveOwnerHint") : t("leaveHint")}
        confirmLabel={t("leave")}
        destructive
        loading={leave.isPending}
        onConfirm={() => confirmLeave().catch(ignore)}
      />
    </>
  );
}
