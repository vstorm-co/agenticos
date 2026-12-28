"use client";

import { useTranslations } from "next-intl";
import { useContext, useEffect, useState } from "react";
import { toast } from "sonner";
import { useAuthStore, useOrgStore } from "@/stores";
import { AnswerPart, useAnswerInfo } from "./answer-context";

/** Key the mounted control by its stable render ID, but only persist real conversation IDs. */
export function useAnswerBlock(kind: "choice" | "sort" | "code", start?: number) {
  const scope = useAnswerInfo()?.choiceScope;
  const user = useAuthStore((state) => state.user?.id);
  const org = useOrgStore((state) => state.activeOrgId);
  const part = useContext(AnswerPart);
  const key = (id?: string) => JSON.stringify([user, org, scope?.conversationId, id, part, start]);
  const privateScope = user && org && scope;
  return {
    renderKey: key(scope?.renderId),
    storageKey:
      privateScope && scope.savedId && start !== undefined
        ? `agenticos:${kind}:v1:${key(scope.savedId)}`
        : undefined,
    conversationId: privateScope ? scope.conversationId : undefined,
  };
}

function read(key?: string) {
  if (!key || typeof window === "undefined") return null;
  try {
    return window.localStorage.getItem(key);
  } catch (error) {
    if (!(error instanceof DOMException)) throw error;
    return null;
  }
}

/** Persist control state only, never the answer, its labels or the selected offer text. */
export function useAnswerPreference<T extends boolean | number | number[]>(
  storageKey: string | undefined,
  restore: (stored: string | null) => T,
) {
  const t = useTranslations("chatChoices");
  const [value, setValue] = useState(() => restore(read(storageKey)));
  const [touched, setTouched] = useState(false);
  // A user can interact before message_saved supplies the permanent message ID.
  useEffect(() => {
    if (!storageKey || !touched) return;
    try {
      localStorage.setItem(storageKey, JSON.stringify(value));
    } catch (error) {
      if (!(error instanceof DOMException)) throw error;
      toast.warning(t("storage"), { id: "choice-storage" });
    }
  }, [storageKey, touched, value, t]);
  function change(next: T) {
    setTouched(true);
    setValue(next);
  }
  return [value, change] as const;
}
