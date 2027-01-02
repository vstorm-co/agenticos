import { fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useConversationStore, useSidebarStore } from "@/stores";

import messages from "../../../messages/en.json";
import { PhoneNavBar } from "./phone-nav-bar";

const env = vi.hoisted(() => ({
  phone: true,
  pathname: "/agents",
  search: "",
  can: (() => true) as (permission: string) => boolean,
  navigation: null as readonly string[] | null,
  rooms: true,
}));
vi.mock("@/hooks/use-organizations", () => ({ useRoomsEnabled: () => env.rooms }));
vi.mock("next/navigation", () => ({
  usePathname: () => env.pathname,
  useSearchParams: () => new URLSearchParams(env.search),
}));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => env.phone }));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: env.can }) }));
vi.mock("@/components/settings/console-experience-provider", () => ({
  useConsolePresentation: () => ({ navigation: env.navigation }),
}));
vi.mock("@/components/inbox/inbox-count", () => ({
  InboxCount: () => <span data-testid="inbox-count" />,
}));
vi.mock("@/components/inbox/unread-count", () => ({
  UnreadChatsCount: () => <span data-testid="chats-count" />,
  UnreadRoomsCount: () => <span data-testid="rooms-count" />,
}));

function mount() {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <PhoneNavBar />
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  env.phone = true;
  env.pathname = "/agents";
  env.search = "";
  env.can = () => true;
  env.navigation = null;
  env.rooms = true;
  useConversationStore.setState({ currentConversationId: null });
  useSidebarStore.setState({ isOpen: false });
});

describe("PhoneNavBar", () => {
  it("offers the daily places, a new chat and the full menu, and marks the open one", () => {
    env.pathname = "/pl/room";
    mount();

    expect(screen.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual([
      "/chat",
      "/inbox",
      "/chat?new=workspace",
      "/room",
    ]);
    expect(screen.getByRole("link", { name: "Rooms" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Chat" })).not.toHaveAttribute("aria-current");
    expect(screen.getByRole("link", { name: /^Inbox/ })).toContainElement(
      screen.getByTestId("inbox-count"),
    );
    expect(screen.getByRole("link", { name: "Chat" })).toContainElement(
      screen.getByTestId("chats-count"),
    );
    expect(screen.getByRole("link", { name: "Rooms" })).toContainElement(
      screen.getByTestId("rooms-count"),
    );
  });

  it("leaves out what the sidebar was told to leave out", () => {
    env.navigation = ["chat", "settings"];
    const { unmount } = mount();
    const places = () => screen.getAllByRole("link").map((link) => link.getAttribute("href"));
    expect(places()).toEqual(["/chat", "/chat?new=workspace"]);
    unmount();

    env.navigation = [];
    mount();
    expect(places()).toEqual(["/chat?new=workspace"]);
    expect(screen.getByRole("button", { name: "More" })).toBeVisible();
  });

  it("leaves out rooms where the organization has them off", () => {
    env.rooms = false;
    mount();
    expect(screen.queryByRole("link", { name: /Rooms/ })).toBeNull();
    expect(screen.getByRole("link", { name: /Inbox/ })).toBeVisible();
  });

  it("opens the navigation drawer from More", () => {
    mount();
    const more = screen.getByRole("button", { name: "More" });
    expect(more).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(more);
    expect(useSidebarStore.getState().isOpen).toBe(true);
    expect(more).toHaveAttribute("aria-expanded", "true");
  });

  it("gives an open conversation the whole edge, and only there", () => {
    useConversationStore.setState({ currentConversationId: "c1" });
    env.pathname = "/en/chat";
    const { container, unmount } = mount();
    expect(container).toBeEmptyDOMElement();
    unmount();

    // The conversation stays selected while the person is on another page.
    env.pathname = "/en/agents";
    mount();
    expect(screen.getByRole("navigation")).toBeInTheDocument();
  });

  it("gives an open room the whole edge, and comes back on the list of rooms", () => {
    env.pathname = "/en/room";
    env.search = "id=r1";
    const { container, unmount } = mount();
    expect(container).toBeEmptyDOMElement();
    unmount();

    env.search = "";
    mount();
    expect(screen.getByRole("navigation")).toBeInTheDocument();
  });

  it.each([
    ["the page", "/en/inbox", "Inbox", '<main id="main"></main>', "#main"],
    [
      "the page's own list",
      "/en/room",
      "Rooms",
      '<main id="main"><div data-tab-scroller></div></main>',
      "[data-tab-scroller]",
    ],
  ])("returns to the top of %s when its tab is tapped again", (_, path, name, page, target) => {
    const shell = document.createElement("div");
    shell.innerHTML = page;
    document.body.append(shell);
    const scrollTo = vi.fn();
    shell.querySelector<HTMLElement>(target)!.scrollTo = scrollTo;
    env.pathname = path;
    mount();
    const tab = screen.getByRole("link", { name: new RegExp(`^${name}`) });
    expect(fireEvent.click(tab)).toBe(false);
    expect(scrollTo).toHaveBeenCalledExactlyOnceWith({ top: 0, behavior: "smooth" });
    shell.remove();
  });

  it("opens a tab's plain page while it is filtered, or while another is open", () => {
    const follow = vi.fn((event: Event) => {
      expect(event.defaultPrevented).toBe(false);
      event.preventDefault();
    });
    window.addEventListener("click", follow);
    env.pathname = "/en/inbox";
    env.search = "view=approvals";
    mount();
    fireEvent.click(screen.getByRole("link", { name: /^Inbox/ }));
    fireEvent.click(screen.getByRole("link", { name: "Rooms" }));
    window.removeEventListener("click", follow);
    expect(follow).toHaveBeenCalledTimes(2);
  });

  it("belongs to the phone alone", () => {
    env.phone = false;
    expect(mount().container).toBeEmptyDOMElement();
  });
});
