"use client";

import { useMemo } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { getErrorMessage } from "@/lib/api-error";
import { addReaction, removeReaction } from "@/lib/message-reactions-api";
import { toggledGroups } from "@/lib/reactions";
import { useAuthStore, useChatStore } from "@/stores";
import type { ChatMessage, ReactionGroup } from "@/types";

/**
 * Each saved message's changes still on the way, so they reach the server in order,
 * and the last reactions the server answered with while they did.
 */
const inFlight = new Map<
  string,
  { tail: Promise<void>; pending: number; known?: ReactionGroup[] }
>();

/**
 * Toggle the reader's emoji on one saved message, or `null` where there is
 * nothing to react to yet - a turn still on this tab's own id has no row.
 *
 * The store changes at once; the request goes after any earlier one for the
 * same message, so a quick add then remove reaches the server as add, remove.
 * Only the last answer replaces the reactions: an earlier one describes a
 * state the clicks since have moved past. A refusal undoes its own click, and
 * a refusal that ends the queue shows the last answer the queue had instead,
 * because undoing clicks across writes that did land guesses at the server.
 */
export function useToggleReaction(message: ChatMessage): ((emoji: string) => void) | null {
  const updateMessage = useChatStore((state) => state.updateMessage);
  // The scope's own copy inside the assistant window or a Quick Ask tab, the one
  // `updateMessage` writes to: the main chat's never holds their messages.
  const chat = useChatStore.useApi();
  const me = useAuthStore((state) => state.user);
  const tErrors = useTranslations("errors");
  const savedId = message.persistedId ?? (message.isTemporaryId ? undefined : message.id);
  const conversationId = message.conversationId;

  return useMemo(() => {
    if (!savedId || !conversationId || message.isStreaming) return null;
    return (emoji: string) => {
      const name = me?.full_name || me?.email || "";
      // What is on screen now, after any click still saving - not this render's copy.
      const current =
        chat.getState().messages.find((msg) => msg.id === message.id)?.reactions ?? [];
      const mine = current.some((group) => group.emoji === emoji && group.mine);
      updateMessage(message.id, (msg) => ({
        ...msg,
        reactions: toggledGroups(msg.reactions ?? [], emoji, name),
      }));
      const queue = inFlight.get(savedId) ?? { tail: Promise.resolve(), pending: 0 };
      queue.pending += 1;
      inFlight.set(savedId, queue);
      const settle = (
        reactions: (msg: ChatMessage, last: boolean) => ReactionGroup[] | undefined,
      ) => {
        const last = queue.pending === 1;
        queue.pending -= 1;
        if (last) inFlight.delete(savedId);
        updateMessage(message.id, (msg) => ({ ...msg, reactions: reactions(msg, last) }));
      };
      queue.tail = queue.tail.then(() =>
        (mine
          ? removeReaction(conversationId, savedId, emoji)
          : addReaction(conversationId, savedId, emoji)
        ).then(
          (after) => {
            queue.known = after;
            settle((msg, last) => (last ? after : msg.reactions));
          },
          (error: unknown) => {
            // Toggling the same emoji again undoes this click and keeps any later one.
            settle((msg, last) =>
              last && queue.known ? queue.known : toggledGroups(msg.reactions ?? [], emoji, name),
            );
            toast.error(getErrorMessage(error, tErrors));
          },
        ),
      );
    };
  }, [savedId, conversationId, message.isStreaming, me, message.id, updateMessage, chat, tErrors]);
}
