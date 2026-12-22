"use client";

import { useEffect, useId, useRef, type ReactNode } from "react";
import { NativeDisclosure } from "@/components/ui/native-disclosure";
import { useTranslations } from "next-intl";
import { Hash, Lock } from "lucide-react";

import { ChoiceGroup, FormField, Input, Label, Textarea } from "@/components/ui";
import type { RoomVisibility } from "@/types/room";

/** The server's limits, so the form stops where the request would be refused. */
export const ROOM_NAME_MAX = 80;
export const ROOM_DESCRIPTION_MAX = 500;

export interface RoomDraft {
  name: string;
  description: string;
  visibility: RoomVisibility;
}

/**
 * A room's name, what it is for, and who finds it - for a new room and an existing one.
 *
 * Either way only its members read it; "open" means anybody in the organization
 * may find it and join, which is what the hint under the choice says.
 */
export function RoomFields({
  idPrefix,
  draft,
  onChange,
  errors,
  creating = false,
  open = false,
  children,
}: {
  creating?: boolean;
  /** The organization's own room is open to everybody and stays so. */
  open?: boolean;
  children?: ReactNode;
  idPrefix: string;
  draft: RoomDraft;
  onChange: (next: RoomDraft) => void;
  errors: Readonly<Record<string, string>>;
}) {
  const t = useTranslations("rooms");
  const visibilityLabel = useId();
  const advanced = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (errors.description && advanced.current) advanced.current.open = true;
  }, [errors]);
  const description = (
    <FormField
      label={t("description")}
      htmlFor={`${idPrefix}-description`}
      error={errors.description}
    >
      <Textarea
        value={draft.description}
        onChange={(event) => onChange({ ...draft, description: event.target.value })}
        placeholder={t("descriptionPlaceholder")}
        maxLength={ROOM_DESCRIPTION_MAX}
        rows={2}
      />
    </FormField>
  );
  return (
    <>
      <FormField label={t("name")} htmlFor={`${idPrefix}-name`} error={errors.name}>
        <Input
          value={draft.name}
          onChange={(event) => onChange({ ...draft, name: event.target.value })}
          placeholder={t("namePlaceholder")}
          maxLength={ROOM_NAME_MAX}
        />
      </FormField>
      {!creating && description}
      {!open && (
        <div className="space-y-1.5">
          <Label id={visibilityLabel}>{t("whoFindsIt")}</Label>
          <ChoiceGroup
            labelledBy={visibilityLabel}
            value={draft.visibility}
            onChange={(visibility) => onChange({ ...draft, visibility })}
            options={[
              { value: "open", label: t("open"), icon: Hash },
              { value: "private", label: t("private"), icon: Lock },
            ]}
          />
          <p className="text-muted-foreground text-xs">
            {draft.visibility === "open" ? t("openHint") : t("privateHint")}
          </p>
        </div>
      )}
      {children}
      {creating && (
        <NativeDisclosure ref={advanced}>
          <summary className="text-muted-foreground hover:text-foreground text-[13px]">
            {t("advanced")}
          </summary>
          <div className="pt-2">{description}</div>
        </NativeDisclosure>
      )}
    </>
  );
}
