"use client";

import { useCallback } from "react";

import { ROUTES } from "@/lib/constants";
import { useRouter } from "@/lib/locale-navigation";
import { useAgenticOSAskStore } from "@/stores/agenticos-ask-store";

/**
 * Open a new chat with AgenticOS, with `text` written into its message box for
 * the person to read and send. The chat page takes the words from the store; the
 * `answerer` names the shipped starter, which the agent picker resolves.
 */
export function useAskAgenticOS(): (text?: string) => void {
  const router = useRouter();
  return useCallback(
    (text = "") => {
      useAgenticOSAskStore.getState().ask(text);
      const id = useAgenticOSAskStore.getState().request?.id ?? 0;
      router.push(`${ROUTES.CHAT}?new=ask-${id}&answerer=agenticos`);
    },
    [router],
  );
}
