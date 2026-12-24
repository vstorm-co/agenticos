import { describe, expect, it } from "vitest";

import { roomRelay } from "./room-relay";
import type { ChatMessage } from "@/types";
import type { Agent } from "@/types/agents";

const agents = ["scout", "writer", "legal"].map((id) => ({ id, name: id }) as Agent);
const said = (fields: Partial<ChatMessage>) => ({ content: "", ...fields }) as ChatMessage;
const asked = (...ids: string[]) =>
  said({ role: "user", mentions: ids.map((id) => ({ kind: "participant", id, name: id })) });
const answer = (agentId: string, isStreaming = false) =>
  said({ role: "assistant", agentId, isStreaming });
const names = (messages: ChatMessage[]) => {
  const relay = roomRelay(messages, agents);
  return relay && [relay.holder.id, ...relay.next.map((agent) => agent.id)];
};

describe("who has a room's work", () => {
  it("is the agent answering, and after it whoever the message also asked", () => {
    expect(names([asked("scout", "gone", "writer"), answer("scout", true)])).toEqual([
      "scout",
      "writer",
    ]);
    expect(names([asked("scout", "writer"), answer("scout"), answer("writer", true)])).toEqual([
      "writer",
    ]);
  });

  it("is nobody when no agent the reader knows is at work", () => {
    expect(names([asked("scout"), answer("scout")])).toBeNull();
    expect(names([answer("gone", true)])).toBeNull();
  });

  it("goes on under the question that asked them", () => {
    const question = { ...asked("scout", "writer"), id: "m-1" };
    const root = { messageId: "m-1" } as ChatMessage["replyTo"];
    expect(names([question, { ...answer("scout", true), replyTo: root }])).toEqual([
      "scout",
      "writer",
    ]);
  });

  it("stands alone in a thread that named nobody", () => {
    const root = { messageId: "m-1" } as ChatMessage["replyTo"];
    expect(names([asked("writer"), said({ ...answer("scout", true), replyTo: root })])).toEqual([
      "scout",
    ]);
  });
});
