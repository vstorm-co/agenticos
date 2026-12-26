"use client";

import { useTranslations } from "next-intl";
import { useCallback } from "react";

import { serviceAction } from "@/lib/approval-view";
import { toolEntry, toolLabel } from "@/lib/tool-catalog";
import { titleWords } from "@/lib/tool-steps";

/** "Gmail: send message" in its two halves; French puts a space before the colon, Chinese uses a wide one. */
const NODE_NAME = /^(.+?)\s*[:：]\s*(.+)$/;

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
      const key = `integration_${toolName}.name`;
      const [, product, verb] = (tNode.has(key) && NODE_NAME.exec(tNode(key))) || [];
      if (product && verb)
        return t("actionInService", {
          action: verb.charAt(0).toLocaleUpperCase() + verb.slice(1),
          service: product,
        });
      const { service, action } = serviceAction(toolName, toolEntry(toolName) !== null);
      return service === null
        ? toolLabel(toolName, tTools)
        : t("actionInService", { action, service: titleWords(service) });
    },
    [t, tTools, tNode],
  );
}
