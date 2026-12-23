"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { RoomFields, type RoomDraft } from "./room-fields";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui";
import { useRoomActions } from "@/hooks/use-rooms";
import { submitFailure } from "@/lib/api-error";
import { DIALOG_COLUMN, DIALOG_FORM } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import type { Room, RoomUpdate } from "@/types/room";

function draftOf(room: Room): RoomDraft {
  return { name: room.name, description: room.description ?? "", visibility: room.visibility };
}

/**
 * A room's owner renames it, says what it is for, opens or closes it, and
 * archives it. Only what changed is sent, so saving an untouched name is not a
 * rename the server checks against every other room's. Mounted only while open,
 * so it starts from the room as it is now.
 */
export function RoomSettingsDialog({
  room,
  open,
  onOpenChange,
}: {
  room: Room;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("rooms");
  const common = useTranslations("common");
  const tErrors = useTranslations("errors");
  const { update } = useRoomActions();
  // A refetch must not turn untouched fields into edits.
  const [saved] = useState(() => draftOf(room));
  const [draft, setDraft] = useState<RoomDraft>(saved);
  const [errors, setErrors] = useState<Readonly<Record<string, string>>>({});

  function changes(): RoomUpdate {
    const name = draft.name.trim();
    const description = draft.description.trim();
    return {
      ...(name !== saved.name && { name }),
      ...(description !== saved.description && { description: description || null }),
      ...(draft.visibility !== saved.visibility && { visibility: draft.visibility }),
    };
  }

  async function save(input: RoomUpdate) {
    try {
      await update.mutateAsync({ roomId: room.id, input });
      onOpenChange(false);
    } catch (error) {
      const failure = submitFailure(
        error,
        { fields: ["name", "description", "visibility"], identifiedBy: "name" },
        tErrors,
      );
      setErrors(failure.fields);
      if (failure.toast) toast.error(failure.toast);
    }
  }

  const pending = changes();
  return (
    <Dialog open={open} onOpenChange={(next) => !update.isPending && onOpenChange(next)}>
      <DialogContent className={cn(DIALOG_COLUMN, DIALOG_FORM)}>
        <DialogHeader>
          <DialogTitle>{t("settingsOf", { name: room.name })}</DialogTitle>
          <DialogDescription>{t("settingsHint")}</DialogDescription>
        </DialogHeader>
        <fieldset
          disabled={update.isPending}
          className="-mx-1.5 min-h-0 min-w-0 flex-1 space-y-4 overflow-y-auto px-1.5 py-1"
        >
          <legend className="sr-only">{t("settings")}</legend>
          <RoomFields
            idPrefix={`room-${room.id}`}
            draft={draft}
            onChange={(next) => {
              setDraft(next);
              setErrors({});
            }}
            errors={errors}
            open={room.is_global}
          />
        </fieldset>
        <DialogFooter className={room.is_global ? undefined : "sm:justify-between"}>
          {!room.is_global && (
            <Button
              variant="outline"
              disabled={update.isPending}
              onClick={() => void save({ is_archived: true })}
            >
              {t("archive")}
            </Button>
          )}
          <Button
            disabled={
              Object.keys(pending).length === 0 || draft.name.trim() === "" || update.isPending
            }
            onClick={() => void save(pending)}
          >
            {common("save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
