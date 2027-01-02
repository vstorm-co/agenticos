"use client";

import { useCallback } from "react";

import { ROUTES } from "@/lib/constants";
import { useRouter } from "@/lib/locale-navigation";
import { useAgenticOSAskStore } from "@/stores/agenticos-ask-store";

/**
 * Open a new chat with AgenticOS, with `text` written into its message box for
 * the person to read and send. The chat page takes the words from the store; the
 * `answerer` names the shipped starter, which the agent picker resolves, unless
 * the caller names another agent by its id.
 */
export function useAskAgenticOS(): (text?: string, answerer?: string) => void {
  const router = useRouter();
  return useCallback(
    (text = "", answerer = "agenticos") => {
      useAgenticOSAskStore.getState().ask(text);
      const id = useAgenticOSAskStore.getState().request?.id ?? 0;
      router.push(`${ROUTES.CHAT}?new=ask-${id}&answerer=${encodeURIComponent(answerer)}`);
    },
    [router],
  );
}
