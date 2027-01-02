"use client";

import { useTranslations } from "next-intl";
import { useCallback } from "react";

import { toolStep, type McpServerRef, type ToolStep } from "@/lib/tool-steps";
import type { ToolCall } from "@/types";

/** The line for one tool call, in the reader's language and with its service named. */
export function useToolStep(
  mcpServers: readonly McpServerRef[],
): (call: ToolCall, finished: boolean) => ToolStep {
  const t = useTranslations("chat.tools");
  const tNode = useTranslations("workflowNodes.node");
  return useCallback(
    (call, finished) => toolStep(call.name, call.args, finished, t, mcpServers, call, tNode),
    [mcpServers, t, tNode],
  );
}
