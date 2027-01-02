"use client";

import { useTranslations } from "next-intl";
import { useCallback } from "react";

import { serviceAction } from "@/lib/approval-view";
import { productAction } from "@/lib/product-tools";
import { toolEntry, toolLabel } from "@/lib/tool-catalog";
import { titleWords } from "@/lib/tool-steps";

/**
 * The action an approval would perform, as a translated display label.
 *
 * A connected product's own action has a translated name already - its workflow
 * node's - so "Gmail: send message" is asked as "Send message in Gmail".
 */
export function useActionPhrase(): (toolName: string) => string {
  const t = useTranslations("pages.runs");
  const tTools = useTranslations("chat.tools");
  const tNode = useTranslations("workflowNodes.node");
  return useCallback(
    (toolName: string) => {
      const own = productAction(toolName, tNode);
      if (own !== null) return t("actionInService", { action: own.action, service: own.product });
      const { service, action } = serviceAction(toolName, toolEntry(toolName) !== null);
      return service === null
        ? toolLabel(toolName, tTools)
        : t("actionInService", { action, service: titleWords(service) });
    },
    [t, tTools, tNode],
  );
}
