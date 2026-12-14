import { fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { useChatSidebarStore, useSidebarStore } from "@/stores";
import { createPortal } from "react-dom";
import {
  PhoneChatBar,
  PhoneChatBarProvider,
  usePhoneChatBarSlot,
  usePhoneChatBarTitle,
} from "./phone-chat-bar";

const env = vi.hoisted(() => ({ unread: 0 }));
vi.mock("@/hooks/use-notifications", () => ({
  useUnreadNotificationCount: () => ({ count: env.unread }),
}));

function ChatMenu() {
  const slot = usePhoneChatBarSlot();
  return slot && createPortal(<button type="button">Fixture chat menu</button>, slot);
}

function mount() {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <PhoneChatBarProvider>
        <PhoneChatBar />
        <ChatMenu />
      </PhoneChatBarProvider>
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  env.unread = 0;
  useChatSidebarStore.getState().close();
  useSidebarStore.setState({ isOpen: false });
});

describe("PhoneChatBar", () => {
  it("opens the menu and the conversations, with the chat's own menu beside them", () => {
    mount();

    fireEvent.click(screen.getByRole("button", { name: "Toggle menu" }));
    expect(useSidebarStore.getState().isOpen).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: "Open conversations" }));
    expect(useChatSidebarStore.getState().isOpen).toBe(true);

    const pill = document.querySelector("[data-phone-chat-bar]");
    expect(pill).toContainElement(screen.getByRole("button", { name: "Fixture chat menu" }));
    // A new chat is the list's own first action; the bar does not repeat it.
    expect(screen.queryByRole("button", { name: "New chat" })).not.toBeInTheDocument();
  });

  it("names the open chat on its own background, and forgets it when the chat goes", () => {
    // #3959 round 3: floating buttons over a fading transcript named no chat.
    function Titled({ title }: { title: string }) {
      usePhoneChatBarTitle(title);
      return null;
    }
    const tree = (open: boolean) => (
      <NextIntlClientProvider locale="en" messages={messages}>
        <PhoneChatBarProvider>
          <PhoneChatBar />
          {open && <Titled title="Q1 launch plan" />}
        </PhoneChatBarProvider>
      </NextIntlClientProvider>
    );
    const { rerender } = render(tree(true));
    expect(screen.getByText("Q1 launch plan")).toBeInTheDocument();
    expect(document.querySelector("[data-phone-chat-top]")).toHaveClass("bg-background");

    rerender(tree(false));
    expect(screen.queryByText("Q1 launch plan")).toBeNull();
  });

  it("marks the menu while something in the inbox is unread", () => {
    const { container, unmount } = mount();
    expect(container.querySelector(".bg-destructive")).toBeNull();
    unmount();

    env.unread = 2;
    expect(mount().container.querySelector(".bg-destructive")).not.toBeNull();
  });
});
