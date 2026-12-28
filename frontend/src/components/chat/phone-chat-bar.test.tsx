import { fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { useChatSidebarStore, useConversationStore, useSidebarStore } from "@/stores";
import { createPortal } from "react-dom";
import { PhoneChatBar, PhoneChatBarProvider, usePhoneChatBarSlot } from "./phone-chat-bar";

const env = vi.hoisted(() => ({ unread: 0 }));
vi.mock("@/hooks/use-notifications", () => ({
  useUnreadNotificationCount: () => ({ count: env.unread }),
}));

vi.mock("@/components/inbox/inbox-count", () => ({ InboxCount: () => null }));
vi.mock("@/components/inbox/inbox-page", () => ({
  InboxPage: ({ preview }: { preview?: boolean }) => (preview ? <p>Review the proposal</p> : null),
}));

function ChatMenu() {
  const slot = usePhoneChatBarSlot();
  return slot && createPortal(<button type="button">Fixture chat menu</button>, slot);
}

function mount(openingThread = false) {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <PhoneChatBarProvider>
        <PhoneChatBar openingThread={openingThread} />
        <ChatMenu />
      </PhoneChatBarProvider>
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  env.unread = 0;
  useConversationStore.setState({ currentConversationId: null });
  useChatSidebarStore.getState().close();
  useSidebarStore.setState({ isOpen: false });
});

describe("PhoneChatBar", () => {
  it("opens navigation without a duplicate conversation button", () => {
    mount();

    fireEvent.click(screen.getByRole("button", { name: "Toggle menu" }));
    expect(useSidebarStore.getState().isOpen).toBe(true);

    expect(screen.queryByRole("button", { name: "Open conversations" })).toBeNull();
    expect(useChatSidebarStore.getState().isOpen).toBe(false);

    const pill = document.querySelector("[data-phone-chat-bar]");
    expect(pill).toContainElement(screen.getByRole("button", { name: "Fixture chat menu" }));
    // The empty composer is already a new chat.
    expect(screen.queryByRole("link", { name: "New chat" })).not.toBeInTheDocument();
  });

  it("reserves the new chat action while a linked thread is opening", () => {
    mount(true);
    expect(screen.getByRole("link", { name: "New chat" })).toBeVisible();
  });

  it("opens the shared inbox in place and keeps the conversation mounted", async () => {
    useConversationStore.setState({ currentConversationId: "thread" });
    const { container } = mount();
    const menu = screen.getByRole("button", { name: "Fixture chat menu" });
    expect(screen.getByRole("link", { name: "New chat" })).toHaveAttribute(
      "href",
      "/chat?new=workspace",
    );
    expect(container.querySelector("[data-phone-chat-top]")).toHaveClass("pointer-events-none");
    expect(screen.queryByText("Review the proposal")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Inbox" }));
    expect(await screen.findByText("Review the proposal")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Fixture chat menu" })).toBe(menu);
    expect(useConversationStore.getState().currentConversationId).toBe("thread");
  });

  it("marks the menu while something in the inbox is unread", () => {
    const { container, unmount } = mount();
    expect(container.querySelector(".bg-destructive")).toBeNull();
    unmount();

    env.unread = 2;
    expect(mount().container.querySelector(".bg-destructive")).not.toBeNull();
  });
});
