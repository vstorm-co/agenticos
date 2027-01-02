"use client";

import { useMemo, useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { RoomFields, type RoomDraft } from "./room-fields";
import { MemberPicker } from "@/components/orgs/member-picker";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Label,
} from "@/components/ui";
import { usePermissions } from "@/hooks/use-permissions";
import { Perm } from "@/types/permissions";
import { useMembers } from "@/hooks/use-members";
import { useRoomActions } from "@/hooks/use-rooms";
import { submitFailure } from "@/lib/api-error";
import { DIALOG_COLUMN, DIALOG_FORM } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import type { Room } from "@/types/room";

const EMPTY: RoomDraft = { name: "", description: "", visibility: "open" };

/** A new room: its name, what it is for, who finds it, and the first people in it. */
export function CreateRoomDialog({
  open,
  onOpenChange,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (room: Room) => void;
}) {
  const t = useTranslations("rooms");
  const { can } = usePermissions();
  const mayInvite = can(Perm.membersView);
  const common = useTranslations("common");
  const tErrors = useTranslations("errors");
  const { create } = useRoomActions();
  const orgId = useOrgStore((state) => state.activeOrgId);
  const me = useAuthStore((state) => state.user?.id);
  const { members } = useMembers(open && mayInvite ? (orgId ?? "") : "");
  const [draft, setDraft] = useState<RoomDraft>(EMPTY);
  const [people, setPeople] = useState<string[]>([]);
  const [errors, setErrors] = useState<Readonly<Record<string, string>>>({});
  // The creator is in the room as its owner; offering them is a row that does nothing.
  const candidates = useMemo(
    () => members.filter((member) => member.user_id !== me),
    [members, me],
  );

  function reset() {
    setDraft(EMPTY);
    setPeople([]);
    setErrors({});
  }

  async function submit() {
    try {
      const room = await create.mutateAsync({
        name: draft.name.trim(),
        description: draft.description.trim() || null,
        visibility: draft.visibility,
        member_ids: mayInvite ? people : [],
      });
      reset();
      onOpenChange(false);
      onCreated(room);
    } catch (error) {
      const failure = submitFailure(
        error,
        { fields: ["name", "description", "member_ids"], identifiedBy: "name" },
        tErrors,
      );
      setErrors(failure.fields);
      if (failure.toast) toast.error(failure.toast);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(next) => !create.isPending && onOpenChange(next)}>
      <DialogContent className={cn(DIALOG_COLUMN, DIALOG_FORM)}>
        <DialogHeader>
          <DialogTitle>{t("newRoom")}</DialogTitle>
          <DialogDescription>{t("newRoomHint")}</DialogDescription>
        </DialogHeader>
        <fieldset
          disabled={create.isPending}
          className="-mx-1.5 min-h-0 min-w-0 flex-1 space-y-4 overflow-y-auto px-1.5 py-1"
        >
          <legend className="sr-only">{t("newRoom")}</legend>
          <RoomFields
            creating
            idPrefix="new-room"
            draft={draft}
            onChange={(next) => {
              setDraft(next);
              setErrors({});
            }}
            errors={errors}
          >
            {mayInvite && (
              <div className="space-y-2 [&>button]:w-full [&>button]:justify-start">
                <Label>{t("people")}</Label>
                <MemberPicker
                  members={candidates}
                  selected={people}
                  onToggle={(userId) =>
                    setPeople((chosen) =>
                      chosen.includes(userId)
                        ? chosen.filter((id) => id !== userId)
                        : [...chosen, userId],
                    )
                  }
                  label={(count) => (count === 0 ? t("choosePeople") : t("chosen", { count }))}
                  scope={t("newRoom")}
                />
                {errors.member_ids && (
                  <p role="alert" className="text-destructive-ink text-xs">
                    {errors.member_ids}
                  </p>
                )}
              </div>
            )}
          </RoomFields>
        </fieldset>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={create.isPending}>
            {common("cancel")}
          </Button>
          <Button
            onClick={() => void submit()}
            disabled={draft.name.trim() === "" || create.isPending}
          >
            {t("create")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
