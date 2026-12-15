import { describe, expect, it } from "vitest";

import type { ChatMessage } from "@/types";

import { roomLine, threadsOf } from "./room-threads";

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

  it("gathers each thread's replies under its first message, oldest first", () => {
    const threads = threadsOf(room);
    expect([...threads.keys()]).toEqual(["friday", "lunch"]);
    expect(threads.get("friday")?.map((m) => m.id)).toEqual(["yes", "monday"]);
    expect(threads.get("lunch")?.map((m) => m.id)).toEqual(["pasta"]);
    expect(threads.get("yes")).toBeUndefined();
  });
});
