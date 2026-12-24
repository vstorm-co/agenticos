"use client";

import { useTranslations } from "next-intl";

import { FormField } from "@/components/ui/form-field";
import { NativeSelect } from "@/components/ui/native-select";
import { useRooms } from "@/hooks/use-rooms";

export const NO_ROOM = "";

/**
 * The room a routine's answers are posted in, such as Monday's plan for the team.
 *
 * Only whoever made the routine chooses: it posts there for as long as they are in the
 * room, and everybody in it reads what the agent wrote with their access.
 */
export function RoomPostField({
  value,
  onChange,
  isCreator,
}: {
  value: string;
  onChange: (roomId: string) => void;
  isCreator: boolean;
}) {
  const t = useTranslations("triggers");
  const { rooms } = useRooms({ enabled: isCreator });
  const open = rooms.filter((room) => room.my_role !== null && !room.is_archived);
  if (!isCreator || open.length === 0) return null;
  return (
    <FormField label={t("roomPost.label")} htmlFor="trigger-room" description={t("roomPost.hint")}>
      <NativeSelect
        id="trigger-room"
        value={value}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value={NO_ROOM}>{t("roomPost.none")}</option>
        {open.map((room) => (
          <option key={room.id} value={room.id}>
            {room.name}
          </option>
        ))}
      </NativeSelect>
    </FormField>
  );
}
