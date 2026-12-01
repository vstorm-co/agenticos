"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api-error";
import { mcpAppApprovalStatus, mcpAppCallTool, mcpAppReadResource } from "@/lib/mcp-apps-api";
import type { ActionRequest } from "@/types/chat";

const POLL_MS = 5000;
const MAX_IN_FLIGHT_REQUESTS = 4;

function pause(signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const abort = () => {
      clearTimeout(timer);
      reject(signal.reason);
    };
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", abort);
      resolve();
    }, POLL_MS);
    signal.addEventListener("abort", abort, { once: true });
  });
}

/** Keep each page RPC pending until the exact stored request is decided. */
export function useMcpAppRelay(conversationId: string, messageId: string, toolCallId: string) {
  const [pending, setPending] = useState<ActionRequest[]>([]);
  const controllers = useRef(new Set<AbortController>());
  useEffect(() => {
    const active = controllers.current;
    return () => {
      for (const controller of active) controller.abort();
      active.clear();
    };
  }, [conversationId, messageId, toolCallId]);

  const admit = useCallback(() => {
    if (controllers.current.size >= MAX_IN_FLIGHT_REQUESTS) {
      // i18n-exempt: JSON-RPC refusal sent to the third-party page.
      throw new ApiError(
        429,
        "Too many page requests are waiting. Finish one before starting another.",
      );
    }
    const controller = new AbortController();
    controllers.current.add(controller);
    return controller;
  }, []);

  const callTool = useCallback(
    async (name: string, args: Record<string, unknown>) => {
      const controller = admit();
      const { signal } = controller;
      let approvalId: string | undefined;
      try {
        try {
          return await mcpAppCallTool(conversationId, messageId, toolCallId, name, args);
        } catch (error) {
          if (
            !(error instanceof ApiError) ||
            error.status !== 409 ||
            error.details?.approval_required !== true ||
            typeof error.details.approval_id !== "string"
          ) {
            throw error;
          }
          signal.throwIfAborted();
          approvalId = error.details.approval_id;
          const request: ActionRequest = {
            id: approvalId,
            tool_call_id: toolCallId,
            tool_name: name,
            args,
            account: typeof error.details.account === "string" ? error.details.account : undefined,
            may_decide: error.details.can_decide === true,
            may_approve: error.details.can_decide === true,
          };
          setPending((current) => [...current, request]);
        }
        while (true) {
          signal.throwIfAborted();
          const state = await mcpAppApprovalStatus(
            conversationId,
            messageId,
            toolCallId,
            approvalId,
            signal,
          );
          signal.throwIfAborted();
          if (state.status === "approved") {
            return await mcpAppCallTool(
              conversationId,
              messageId,
              toolCallId,
              name,
              args,
              approvalId,
            );
          }
          if (state.status !== "pending") {
            // i18n-exempt: a JSON-RPC refusal to the page, not console copy
            throw new ApiError(403, "The page request was rejected or expired");
          }
          setPending((current) =>
            current.map((request) =>
              request.id === approvalId
                ? {
                    ...request,
                    may_decide: state.can_decide,
                    may_approve: state.can_decide,
                  }
                : request,
            ),
          );
          await pause(signal);
        }
      } finally {
        controllers.current.delete(controller);
        if (!signal.aborted && approvalId)
          setPending((current) => current.filter((request) => request.id !== approvalId));
      }
    },
    [conversationId, messageId, toolCallId, admit],
  );
  const readResource = useCallback(
    async (uri: string) => {
      const controller = admit();
      try {
        const result = await mcpAppReadResource(
          conversationId,
          messageId,
          toolCallId,
          uri,
          controller.signal,
        );
        controller.signal.throwIfAborted();
        return result;
      } finally {
        controllers.current.delete(controller);
      }
    },
    [conversationId, messageId, toolCallId, admit],
  );
  const cancel = useCallback(() => {
    for (const controller of controllers.current) controller.abort();
    controllers.current.clear();
    setPending([]);
  }, []);
  return { callTool, readResource, pending, cancel };
}
