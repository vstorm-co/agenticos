"use client";

import { useTranslations } from "next-intl";
import { useCallback } from "react";

import { serviceAction } from "@/lib/approval-view";
import { toolEntry, toolLabel } from "@/lib/tool-catalog";
import { titleWords } from "@/lib/tool-steps";

/** The action an approval would perform, as a translated display label. */
export function useActionPhrase(): (toolName: string) => string {
  const t = useTranslations("pages.runs");
  const tTools = useTranslations("chat.tools");
  return useCallback(
    (toolName: string) => {
      const { service, action } = serviceAction(toolName, toolEntry(toolName) !== null);
      return service === null
        ? toolLabel(toolName, tTools)
        : t("actionInService", { action, service: titleWords(service) });
    },
    [t, tTools],
  );
}
