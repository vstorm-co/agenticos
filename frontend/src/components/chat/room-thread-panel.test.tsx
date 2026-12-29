import type { ComponentProps } from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Pin } from "lucide-react";
import { expect, it, vi } from "vitest";

import type { ChatMessage } from "@/types";

import type { ChatInput } from "./chat-input";
import { useChatReadingStore } from "@/stores/chat-reading-store";
import { RoomThreadPanel } from "./room-thread-panel";
import { useRoomThreads } from "./room-threads";

const followed = vi.hoisted(() => vi.fn());
vi.mock("@/hooks/use-follow-content", () => ({ useFollowContent: followed }));
vi.mock("./message-list", () => ({
  MessageList: ({ messages }: { messages: ChatMessage[] }) => (
    <>
      {messages.map((message) => (
        <div key={message.id} data-message-id={message.id} />
      ))}
      <Kept />
    </>
  ),
}));
function Kept() {
  return useRoomThreads()
    ?.keep?.({ id: "m-2", content: "Yes" })
    .map((action) => <p key={action.id}>{action.label}</p>);
}
vi.mock("./chat-input", () => ({ ChatInput: () => <textarea aria-label="Reply" /> }));

const workspace = vi.hoisted(() => ({ value: null as unknown }));
vi.mock("./chat-workspace-context", () => ({ useChatWorkspace: () => workspace.value }));
vi.mock("@/hooks/use-room-activity", () => ({
  useRoomActivity: () => ({ tasks: [{ id: "t-1" }], readers: [] }),
}));

const root: ChatMessage = { id: "m-1", role: "user", content: "Friday?", timestamp: new Date(0) };

function thread(contained = false, replies: ChatMessage[] = []) {
  const onClose = vi.fn();
  render(
    <RoomThreadPanel
      root={root}
      replies={replies}
      contained={contained}
      onClose={onClose}
      onAnswer={vi.fn()}
      composer={{ onSend: vi.fn() } as unknown as ComponentProps<typeof ChatInput>}
      present={new Set()}
      roomAccess={{ keep: () => [{ id: "pin", label: "Pin", icon: Pin, onSelect: vi.fn() }] }}
    />,
  );
  return onClose;
}

it("takes the whole room when asked, keeps the reply, and Escape returns before it closes", async () => {
  const onClose = thread();
  await userEvent.type(screen.getByRole("textbox", { name: "Reply" }), "Yes");
  await userEvent.click(screen.getByRole("button", { name: "Open full screen" }));
  expect(screen.getByRole("button", { name: "Exit full screen" })).toBeVisible();
  expect(screen.getByRole("textbox", { name: "Reply" })).toHaveValue("Yes");

  await userEvent.keyboard("{Escape}");
  expect(screen.getByRole("button", { name: "Open full screen" })).toBeVisible();
  expect(onClose).not.toHaveBeenCalled();
  await userEvent.keyboard("{Escape}");
  expect(onClose).toHaveBeenCalledOnce();
});

it("offers no full screen where it already has the whole width", () => {
  thread(true);
  expect(screen.queryByRole("button", { name: "Open full screen" })).toBeNull();
});

it("keeps a reply as the room keeps a message", () => {
  thread();
  expect(screen.getAllByText("Pin").length).toBeGreaterThan(0);
});

it("stops at the start of an answer being written, for a reader who does not follow", () => {
  const answer: ChatMessage = {
    id: "m-2",
    role: "assistant",
    content: "Yes",
    timestamp: new Date(0),
    isStreaming: true,
  };
  const stop = () => (followed.mock.lastCall?.[3] as () => HTMLElement | null)();
  thread(false, [answer]);
  expect(stop()).toBeNull();
  useChatReadingStore.getState().set({ followAnswers: false });
  expect(stop()).toHaveAttribute("data-message-id", "m-2");
  cleanup();

  // Opened after it was written, a thread starts at its end.
  thread(false, [{ ...answer, isStreaming: false }]);
  expect(stop()).toBeNull();
  useChatReadingStore.getState().set({ followAnswers: true });
});

it("opens the room's tasks and files from the thread", async () => {
  const openPanel = vi.fn();
  workspace.value = { room: { id: "r-1" }, openPanel, activePanel: null };
  render(
    <RoomThreadPanel
      root={root}
      replies={[]}
      contained
      onClose={vi.fn()}
      onAnswer={vi.fn()}
      composer={{ onSend: vi.fn() } as unknown as ComponentProps<typeof ChatInput>}
      present={new Set()}
      roomAccess={{ roomId: "r-1" }}
    />,
  );
  const tasks = screen.getByRole("button", { name: /^Tasks/ });
  await userEvent.click(tasks);
  expect(openPanel).toHaveBeenCalledWith("tasks", tasks);
  workspace.value = null;
});
