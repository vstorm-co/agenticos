"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { useModelProviders } from "@/hooks/use-model-providers";
import { useSavedChatControls } from "@/hooks/use-saved-chat-controls";
import { useStart } from "@/hooks/use-start";
import { choosableForOthers } from "@/lib/model-profiles";
import type { ChatMessage, ChatMessageFile } from "@/types/chat";
import type { Mentionable } from "@/types/mention";
import type { ModelProfile } from "@/types/providers";

/** Long enough to read what was connected before the answer takes its place. */
export const START_PAUSE_MS = 900;

/**
 * Put a model the reader just connected behind their chat.
 *
 * One the whole organization may use also publishes AgenticOS on it, the way first
 * setup does, so a colleague waiting for a model gets an answer too. Somebody's own
 * subscription stays the model of their own chats.
 */
export function useChatModelConnected(): (profile: ModelProfile) => Promise<void> {
  const onboarding = useStart();
  const saved = useSavedChatControls();
  const { profiles } = useModelProviders({ silentCreate: true });
  return async (profile) => {
    const data = onboarding.data;
    if (data?.can_prepare && data.agents.length === 0 && choosableForOthers(profile, profiles)) {
      try {
        await onboarding.prepare.mutateAsync(profile.id);
      } catch {
        // Sharing it is a bonus; the person's own chat below runs on it either way.
      }
    }
    saved.update({ modelProfileId: profile.id });
  };
}

/** A command the agent kept because it had no model to start on. */
export interface WaitingCommand {
  /** The reply that keeps it, while nothing came after; null when none waits. */
  messageId: string | null;
  text: string;
  /** Replies whose command was started since. */
  startedIds: ReadonlySet<string>;
  /** What was just connected, between that and the answer; empty for somebody else's model. */
  starting: string | null;
  /** Send the command again, as the same message, once a model is there. */
  start: (connected: string) => void;
}

const NOTHING: WaitingCommand = {
  messageId: null,
  text: "",
  startedIds: new Set(),
  starting: null,
  start: () => {},
};
export const WaitingCommandContext = createContext<WaitingCommand>(NOTHING);
export const useWaitingCommand = () => useContext(WaitingCommandContext);

const idOf = (message: ChatMessage) => message.persistedId ?? message.id;
const keepsCommand = (message: ChatMessage) =>
  message.role === "assistant" && message.parts?.some((part) => part.type === "model_setup");

type Send = (
  content: string,
  fileIds?: string[],
  files?: ChatMessageFile[],
  mentions?: Mentionable[],
  retryOf?: string,
) => void;

export function useWaitingCommandState(
  messages: readonly ChatMessage[],
  meId: string | undefined,
  send: Send,
): WaitingCommand {
  const [starting, setStarting] = useState<{ messageId: string; connected: string } | null>(null);
  const last = messages.at(-1);
  const waiting = last && keepsCommand(last) ? last : undefined;
  // The reply keeps the last question asked, whoever asked it. Looking past a
  // colleague's for one of the reader's own would send an answered command again.
  const asked = waiting ? messages.findLast((message) => message.role === "user") : undefined;
  const command = !asked?.sender || asked.sender.user_id === meId ? asked : undefined;
  const messageId = waiting && command ? idOf(waiting) : null;

  const startedIds = useMemo(() => {
    const ids = new Set<string>();
    let kept: string | null = null;
    for (const message of messages) {
      if (keepsCommand(message)) kept = idOf(message);
      else if (message.role === "assistant" && kept !== null) {
        ids.add(kept);
        kept = null;
      }
    }
    return ids;
  }, [messages]);

  const go = useRef<() => void>(() => {});
  useEffect(() => {
    go.current = () => {
      if (!command) return;
      send(
        command.content,
        command.fileIds,
        command.files,
        command.mentions,
        command.isTemporaryId ? undefined : idOf(command),
      );
    };
  });
  const active = starting !== null && starting.messageId === messageId ? starting : null;
  useEffect(() => {
    if (active === null) return;
    const timer = window.setTimeout(() => go.current(), START_PAUSE_MS);
    return () => window.clearTimeout(timer);
  }, [active]);

  const start = useCallback(
    (connected: string) => {
      if (messageId !== null) setStarting({ messageId, connected });
    },
    [messageId],
  );
  return useMemo(
    () => ({
      messageId,
      text: command?.content ?? "",
      startedIds,
      starting: active?.connected ?? null,
      start,
    }),
    [messageId, command?.content, startedIds, active, start],
  );
}
