import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { expect, it, vi } from "vitest";

import { AppChat } from "./app-chat";

const picked = vi.hoisted(() => vi.fn());
vi.mock("@/components/agents/agent-avatar", () => ({ AgentAvatar: () => null }));
vi.mock("@/components/chat/chat-container", () => ({
  ChatContainer: ({
    page,
    emptyState,
  }: {
    page: string;
    emptyState: (onPick: (prompt: string) => void) => ReactNode;
  }) => <div data-testid={page}>{emptyState(picked)}</div>,
}));

const AGENT = { id: "a1", slug: "maker", name: "Maker", has_avatar: false, avatar_color: null };

it("chats with the app's agent about the page on screen", async () => {
  const close = vi.fn();
  render(
    <AppChat artifact={{ id: "app-1", title: "Prices" }} agent={AGENT} open onClose={close} />,
  );
  expect(screen.getByTestId("/apps/app-1")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /explain/i }));
  expect(picked).toHaveBeenCalledWith(expect.stringContaining("Prices"));
  await userEvent.click(screen.getByRole("button", { name: "Close the chat" }));
  expect(close).toHaveBeenCalledOnce();
});

it("stays mounted while it is closed, so a running turn is kept", () => {
  render(
    <AppChat
      artifact={{ id: "app-1", title: "Prices" }}
      agent={AGENT}
      open={false}
      onClose={vi.fn()}
    />,
  );
  expect(screen.getByTestId("/apps/app-1").closest("aside")).toHaveClass("hidden");
});
