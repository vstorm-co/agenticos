"use client";

import { useTranslations } from "next-intl";

import type { Trigger } from "@/types/triggers";

/** Whose a routine is, in words, or null where its reader may not know. */
export function useRoutineOwner() {
  const t = useTranslations("watches");
  const tRail = useTranslations("chat.rail");
  return (routine: Pick<Trigger, "created_by_name" | "created_by_left">): string | null => {
    if (routine.created_by_left) return t("ownedBy", { name: tRail("formerMember") });
    return routine.created_by_name ? t("ownedBy", { name: routine.created_by_name }) : null;
  };
}
