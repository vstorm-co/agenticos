import type { ComponentProps } from "react";
import { act, cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Pin } from "lucide-react";
import { expect, it, vi } from "vitest";

import type { ChatMessage } from "@/types";

import type { ChatInput } from "./chat-input";
import { useChatReadingStore } from "@/stores/chat-reading-store";
import { useSourcesPanelStore } from "@/stores/sources-panel-store";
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

it("waits, draft and all, under the room's panel and closes only when it is on top", async () => {
  const close = vi.fn();
  const setThread = vi.fn();
  const beside = (activePanel: string | null) => ({ activePanel, close, setThread });
  workspace.value = beside(null);
  const onClose = vi.fn();
  const panel = () => (
    <RoomThreadPanel
      root={root}
      replies={[]}
      contained={false}
      onClose={onClose}
      onAnswer={vi.fn()}
      composer={{ onSend: vi.fn() } as unknown as ComponentProps<typeof ChatInput>}
      present={new Set()}
    />
  );
  const view = render(panel());
  const column = screen.getByRole("complementary", { name: "Thread" });
  expect(column).toHaveClass("workspace-arrive");
  expect(setThread).toHaveBeenLastCalledWith(true);
  await userEvent.type(screen.getByRole("textbox", { name: "Reply" }), "Yes");

  workspace.value = beside("tasks");
  view.rerender(panel());
  expect(column).not.toBeVisible();
  await userEvent.keyboard("{Escape}");
  expect(close).toHaveBeenCalledOnce();

  // The room's sources stand in the same place, and close themselves.
  workspace.value = beside(null);
  act(() => useSourcesPanelStore.setState({ isOpen: true }));
  view.rerender(panel());
  expect(column).not.toBeVisible();
  await userEvent.keyboard("{Escape}");
  expect(onClose).not.toHaveBeenCalled();

  act(() => useSourcesPanelStore.setState({ isOpen: false }));
  expect(column).toBeVisible();
  expect(column).not.toHaveClass("workspace-arrive");
  expect(screen.getByRole("textbox", { name: "Reply" })).toHaveValue("Yes");
  await userEvent.keyboard("{Escape}");
  expect(onClose).toHaveBeenCalledOnce();
  view.unmount();
  expect(setThread).toHaveBeenLastCalledWith(false);
  workspace.value = null;
});
