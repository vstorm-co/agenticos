import { useMemo } from "react";
import { useTranslations } from "next-intl";

import { extractSources, type SourceItem } from "@/lib/chat-sources";
import type { ChatMessage } from "@/types";

/** Finished answers never change, and reading their tool results again on every token is not free. */
const read = new WeakMap<ChatMessage, SourceItem[]>();

function sourcesOf(message: ChatMessage, t: ReturnType<typeof useTranslations<"chat">>) {
  const known = read.get(message);
  if (known) return known;
  const found = extractSources(message, t);
  read.set(message, found);
  return found;
}

/** Every document and page the finished answers of a conversation read. */
export function useConversationSources(messages: readonly ChatMessage[]): SourceItem[] {
  const t = useTranslations("chat");
  return useMemo(
    () =>
      messages.flatMap((message) =>
        message.role === "assistant" && !message.isStreaming ? sourcesOf(message, t) : [],
      ),
    [messages, t],
  );
}
