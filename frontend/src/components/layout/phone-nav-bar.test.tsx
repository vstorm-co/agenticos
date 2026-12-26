import { fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { NAV_GROUPS } from "@/lib/nav-sections";
import { useConversationStore, useSidebarStore } from "@/stores";

import messages from "../../../messages/en.json";
import { PhoneNavBar } from "./phone-nav-bar";

const env = vi.hoisted(() => ({
  phone: true,
  pathname: "/agents",
  search: "",
  can: (() => true) as (permission: string) => boolean,
  navigation: null as readonly string[] | null,
}));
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
  useConversationStore.setState({ currentConversationId: null });
  useSidebarStore.setState({ isOpen: false });
});

describe("PhoneNavBar", () => {
  it("offers the daily places, a new chat and the full menu, and marks the open one", () => {
    env.pathname = "/pl/agents/a1";
    mount();

    expect(screen.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual([
      "/chat",
      "/inbox",
      "/chat?new=workspace",
      "/agents",
    ]);
    expect(screen.getByRole("link", { name: "Agents" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Chat" })).not.toHaveAttribute("aria-current");
    expect(screen.getByRole("link", { name: /^Inbox/ })).toContainElement(
      screen.getByTestId("inbox-count"),
    );
    expect(screen.getByRole("link", { name: "Chat" })).toContainElement(
      screen.getByTestId("chats-count"),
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

  it("opens the navigation drawer from More", () => {
    mount();
    const more = screen.getByRole("button", { name: "More" });
    expect(more).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(more);
    expect(useSidebarStore.getState().isOpen).toBe(true);
    expect(more).toHaveAttribute("aria-expanded", "true");
  });

  it("leaves out a destination the person may not open", () => {
    const agents = NAV_GROUPS.flatMap((group) => group.items).find(
      (item) => item.labelKey === "agents",
    )!;
    expect(agents.permission).toBeDefined();
    env.can = (permission) => permission !== agents.permission;
    mount();
    expect(screen.queryByRole("link", { name: "Agents" })).toBeNull();
    expect(screen.getByRole("button", { name: "More" })).toBeInTheDocument();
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

  it("belongs to the phone alone", () => {
    env.phone = false;
    expect(mount().container).toBeEmptyDOMElement();
  });
});
