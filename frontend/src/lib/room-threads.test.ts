import { describe, expect, it } from "vitest";

import type { ChatMessage } from "@/types";

import { answering, roomAgents, roomLine, roomTurns, threadsOf } from "./room-threads";
import type { Agent } from "@/types/agents";

function message(id: string, thread?: string): ChatMessage {
  return {
    id,
    role: "user",
    content: id,
    timestamp: new Date(0),
    replyTo: thread === undefined ? undefined : { messageId: thread, role: "user", excerpt: "" },
  };
}

const room = [
  message("friday"),
  message("yes", "friday"),
  message("lunch"),
  message("monday", "friday"),
  message("pasta", "lunch"),
];

describe("a room's threads (#3902)", () => {
  it("keeps every reply out of the room's own line", () => {
    expect(roomLine(room).map((m) => m.id)).toEqual(["friday", "lunch"]);
  });

  it("interleaves replies with joined turns without replaying the source segments", () => {
    const first = message("a");
    const last = message("b");
    const joined = { ...last, renderKey: first.id };
    const reply = { ...message("stream", "friday"), isStreaming: true };
    const revision = message("latest");
    const turns = roomTurns([first, reply, last, revision], [joined, revision]);
    expect(turns).toEqual([reply, joined, revision]);
    expect(turns[1]).toBe(joined);
  });

  it("gathers each thread's replies under its first message, oldest first", () => {
    const threads = threadsOf(room);
    expect([...threads.keys()]).toEqual(["friday", "lunch"]);
    expect(threads.get("friday")?.map((m) => m.id)).toEqual(["yes", "monday"]);
    expect(threads.get("lunch")?.map((m) => m.id)).toEqual(["pasta"]);
    expect(threads.get("yes")).toBeUndefined();
  });

  const scout = { id: "a-scout", name: "Scout" } as Agent;
  const ledger = { id: "a-ledger", name: "Ledger" } as Agent;
  const said = (id: string, agentId: string, isStreaming = false): ChatMessage => ({
    ...message(id),
    role: "assistant",
    agentId,
    isStreaming,
  });

  it("names the agents that answered in the room, once each, in a thread too", () => {
    const answers = [said("1", "a-scout"), said("2", "a-ledger"), said("3", "a-scout")];
    answers[1]!.replyTo = { messageId: "friday", role: "user", excerpt: "" };
    // An agent the reader cannot see is left out rather than drawn as nobody.
    const all = [...room, ...answers, said("4", "a-gone")];
    expect(roomAgents(all, [scout, ledger]).map((agent) => agent.name)).toEqual([
      "Scout",
      "Ledger",
    ]);
  });

  it("counts earlier agents even when the last page has only people", () => {
    expect(roomAgents(room, [scout], [{ id: scout.id }, { id: "hidden" }])).toEqual([scout]);
  });

  it("names the agents answering now, and nobody once they finish", () => {
    const now = [said("1", "a-scout"), said("2", "a-ledger", true)];
    expect(answering(now, [scout, ledger])).toEqual(["Ledger"]);
    expect(answering([said("1", "a-scout")], [scout, ledger])).toEqual([]);
  });
});
