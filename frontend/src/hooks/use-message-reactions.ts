"use client";

import { useCallback } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { getErrorMessage } from "@/lib/api-error";
import { addReaction, removeReaction } from "@/lib/message-reactions-api";
import { toggledGroups } from "@/lib/reactions";
import { useAuthStore, useChatStore } from "@/stores";
import type { ChatMessage } from "@/types";

/**
 * Toggle the reader's emoji on one saved message, or `null` where there is
 * nothing to react to yet - a turn still on this tab's own id has no row.
 *
 * The store is changed before the request and set from the server's answer
 * after it; a refusal puts back what was there.
 */
export function useToggleReaction(message: ChatMessage): ((emoji: string) => void) | null {
  const updateMessage = useChatStore((state) => state.updateMessage);
  const me = useAuthStore((state) => state.user);
  const tErrors = useTranslations("errors");
  const savedId = message.persistedId ?? (message.isTemporaryId ? undefined : message.id);
  const conversationId = message.conversationId;
  const groups = message.reactions;

  const toggle = useCallback(
    (emoji: string) => {
      if (!savedId || !conversationId) return;
      const before = groups ?? [];
      const mine = before.some((group) => group.emoji === emoji && group.mine);
      const name = me?.full_name || me?.email || "";
      updateMessage(message.id, (msg) => ({
        ...msg,
        reactions: toggledGroups(msg.reactions ?? [], emoji, name),
      }));
      const request = mine
        ? removeReaction(conversationId, savedId, emoji)
        : addReaction(conversationId, savedId, emoji);
      request.then(
        (after) => updateMessage(message.id, (msg) => ({ ...msg, reactions: after })),
        (error: unknown) => {
          updateMessage(message.id, (msg) => ({ ...msg, reactions: before }));
          toast.error(getErrorMessage(error, tErrors));
        },
      );
    },
    [savedId, conversationId, groups, me, message.id, updateMessage, tErrors],
  );

  return savedId && conversationId && !message.isStreaming ? toggle : null;
}
