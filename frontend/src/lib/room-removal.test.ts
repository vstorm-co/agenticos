import { expect, it } from "vitest";

import { removeFromRoom } from "./room-removal";
import { createChatStore } from "@/stores/chat-store";
import { createConversationStore } from "@/stores/conversation-store";
import type { ChatMessage } from "@/types";
import type { ConversationMessage } from "@/types/conversation";

const SECRET = "The price is 40";

const drawn = (fields: Partial<ChatMessage>): ChatMessage => ({
  id: "m-1",
  role: "user",
  content: "Hi",
  timestamp: new Date(0),
  ...fields,
});
const stored = (fields: Partial<ConversationMessage>): ConversationMessage => ({
  id: "m-1",
  conversation_id: "r-1",
  role: "user",
  content: "Hi",
  created_at: "2026-12-21T10:00:00Z",
  ...fields,
});

it("takes a message back wherever the tab holds its words", () => {
  const chat = createChatStore();
  const conversation = createConversationStore();
  const quoted = { messageId: "m-2", role: "user" as const, excerpt: SECRET };
  chat.setState({
    messages: [
      drawn({ id: "m-1" }),
      drawn({ id: "m-2", content: SECRET }),
      drawn({ id: "m-3", replyTo: { messageId: "m-1", role: "user", excerpt: "Hi", quoted } }),
    ],
  });
  const wire = { message_id: "m-2", role: "user" as const, excerpt: SECRET };
  const rows = [
    stored({ id: "m-1" }),
    stored({ id: "m-2", content: SECRET }),
    stored({
      id: "m-3",
      reply_to: { message_id: "m-1", role: "user", excerpt: "Hi", quoted: wire },
    }),
  ];
  conversation.getState().setCurrentMessages(rows);

  removeFromRoom(chat.getState(), conversation.getState(), ["m-2"]);

  expect(JSON.stringify(chat.getState().messages)).not.toContain(SECRET);
  expect(chat.getState().messages[1]).toMatchObject({ content: "", roomRemoved: true });
  expect(chat.getState().messages[2]!.replyTo!.excerpt).toBe("Hi");
  expect(JSON.stringify(conversation.getState().currentMessages)).not.toContain(SECRET);
  expect(conversation.getState().currentMessages[0]).toBe(rows[0]);

  // A page asked for before the removal may still answer with the words.
  conversation.getState().setCurrentMessages(rows);
  expect(JSON.stringify(conversation.getState().currentMessages)).not.toContain(SECRET);
  expect(conversation.getState().currentMessages[1]).toMatchObject({ room_removed: true });
});
