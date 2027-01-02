import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import type { ChatMessage } from "@/types/chat";

import { JumpToLatest } from "./jump-to-latest";

const message = (over: Partial<ChatMessage>): ChatMessage =>
  ({ id: "m-1", role: "assistant", content: "", timestamp: new Date(0), ...over }) as ChatMessage;

it("is an arrow until an answer arrives, then says so, and goes there", async () => {
  const onJump = vi.fn();
  const props = { agent: undefined, onJump };
  const view = render(<JumpToLatest {...props} latest={message({})} />);
  await userEvent.click(screen.getByRole("button", { name: "Jump to the latest message" }));
  expect(onJump).toHaveBeenCalledOnce();

  view.rerender(
    <JumpToLatest
      latest={message({ id: "m-2", agentId: "a-1", isStreaming: true })}
      agent={{ slug: "ada", hasAvatar: false }}
      onJump={onJump}
    />,
  );
  expect(screen.getByRole("button", { name: "Answering" })).toBeVisible();
  view.rerender(<JumpToLatest {...props} latest={message({ id: "m-2" })} />);
  expect(screen.getByRole("button", { name: "New answer" })).toBeVisible();
});

it("says an answer is being written when the reader scrolled up during it", () => {
  render(
    <JumpToLatest latest={message({ isStreaming: true })} agent={undefined} onJump={vi.fn()} />,
  );
  expect(screen.getByRole("button", { name: "Answering" })).toBeVisible();
});

it("stays an arrow in a conversation with nothing in it yet", () => {
  render(<JumpToLatest latest={undefined} agent={undefined} onJump={vi.fn()} />);
  expect(screen.getByRole("button", { name: "Jump to the latest message" })).toBeVisible();
});
