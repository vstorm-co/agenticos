import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { ChatMessage } from "@/types";
import type { Agent } from "@/types/agents";

import { RoomThreadsContext, roomThread, ThreadLink, type RoomThreads } from "./room-threads";

const anna = { user_id: "u-2", name: "Anna", has_avatar: false, avatar_color: null };

function message(overrides: Partial<ChatMessage>): ChatMessage {
  return { id: "m-1", role: "user", content: "", timestamp: new Date(0), ...overrides };
}

describe("the thread a reply is written in (#3902)", () => {
  it("is answered by the agent whose message heads it", () => {
    expect(
      roomThread(
        message({
          id: "m-9",
          role: "assistant",
          content: "**Booked** for Friday.",
          agentId: "a-1",
        }),
      ),
    ).toEqual({
      root: { messageId: "m-9", role: "assistant", excerpt: "Booked for Friday.", agentId: "a-1" },
      agentId: "a-1",
    });
  });

  it("is a person's when a person's message heads it", () => {
    expect(roomThread(message({ id: "m-3", content: "Friday?", sender: anna }))).toEqual({
      root: { messageId: "m-3", role: "user", excerpt: "Friday?", sender: anna },
    });
  });

  it("is the asked agent's when a question to it heads it", () => {
    const thread = roomThread(
      message({
        id: "m-3",
        content: "@Scout Friday?",
        sender: anna,
        mentions: [{ kind: "participant", id: "a-1", name: "Scout" }],
      }),
    );
    expect(thread.agentId).toBe("a-1");
    expect(thread.root.agentId).toBeUndefined();
  });

  it("stays a person's when the reply quoted in it is an agent's", () => {
    const quoted = { messageId: "m-4", role: "assistant" as const, excerpt: "Yes", agentId: "a-1" };
    const thread = roomThread(message({ id: "m-3", sender: anna }), quoted);
    expect(thread.agentId).toBeUndefined();
    expect(thread.root.quoted).toEqual(quoted);
  });
});

describe("the link under a message heading a thread (#3902)", () => {
  const scout = { id: "a-1", slug: "scout", has_avatar: false, avatar_color: null } as Agent;
  const at = (minute: number) => new Date(Date.UTC(2026, 10, 6, 9, minute));
  const replies = [
    message({ id: "r-1", sender: anna, timestamp: at(10) }),
    message({ id: "r-2", role: "assistant", agentId: "a-1", timestamp: at(12) }),
    message({ id: "r-3", sender: anna, timestamp: at(14) }),
    message({ id: "r-4", timestamp: at(15) }),
    message({ id: "r-5", sender: { ...anna, user_id: "u-3", name: "Jan" }, timestamp: at(20) }),
  ];

  function link(threads: RoomThreads) {
    return render(
      <RoomThreadsContext value={threads}>
        <ThreadLink message={message({ id: "m-1" })} agents={new Map([["a-1", scout]])} />
      </RoomThreadsContext>,
    );
  }

  it("shows who answered, once each and three at most, and when the last did", async () => {
    const open = vi.fn();
    const { container } = link({ open, replies: () => replies });

    // Anna answered twice, then the agent, the reader and Jan: three faces.
    expect(container.querySelectorAll("[data-thread-face]")).toHaveLength(3);
    const last = at(20).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    expect(screen.getByText(`last at ${last}`)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "5 replies" }));
    expect(open).toHaveBeenCalledWith("m-1");
  });

  it("says that an answer in it waits for a decision", () => {
    link({
      open: vi.fn(),
      replies: () => [message({ id: "r-1", role: "assistant", agentId: "a-1", runId: "run-1" })],
      waiting: (runId) => runId === "run-1",
    });
    expect(screen.getByText("Waiting for approval")).toBeVisible();
    expect(screen.queryByText(/last at/)).toBeNull();
  });

  it("draws an agent no longer listed as an agent, not as nobody", () => {
    const { container } = link({
      open: vi.fn(),
      replies: () => [
        message({ id: "r-9", role: "assistant", agentId: "a-gone", timestamp: at(30) }),
      ],
    });
    const face = container.querySelector("[data-thread-face]");
    expect(face?.querySelector("svg")).not.toBeNull();
    expect(screen.getByRole("button", { name: "1 reply" })).toBeVisible();
  });

  it("distinguishes a former member from the reader", () => {
    const { container } = link({
      open: vi.fn(),
      replies: () => [message({ id: "gone", senderGone: true }), message({ id: "mine" })],
    });
    const faces = container.querySelectorAll("[data-thread-face]");
    expect(faces).toHaveLength(2);
    expect(faces[0]?.querySelector("svg")).not.toBeNull();
  });

  it("is absent with no replies, and inside the thread already open", () => {
    const { container, unmount } = link({ open: vi.fn(), replies: () => [] });
    expect(container).toBeEmptyDOMElement();
    unmount();
    expect(link({ replies: () => replies }).container).toBeEmptyDOMElement();
  });
});
