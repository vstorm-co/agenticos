import type { ComponentProps } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import type { ChatMessage } from "@/types";

import type { ChatInput } from "./chat-input";
import { RoomThreadPanel } from "./room-thread-panel";

vi.mock("./message-list", () => ({ MessageList: () => null }));
vi.mock("./chat-input", () => ({ ChatInput: () => <textarea aria-label="Reply" /> }));

const root: ChatMessage = { id: "m-1", role: "user", content: "Friday?", timestamp: new Date(0) };

function thread(contained = false) {
  const onClose = vi.fn();
  render(
    <RoomThreadPanel
      root={root}
      replies={[]}
      contained={contained}
      onClose={onClose}
      onAnswer={vi.fn()}
      composer={{ onSend: vi.fn() } as unknown as ComponentProps<typeof ChatInput>}
      present={new Set()}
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
