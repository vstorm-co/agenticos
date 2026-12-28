import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

const place = vi.hoisted(() => ({ path: "/room", phone: true }));
vi.mock("next/navigation", () => ({ usePathname: () => place.path }));
vi.mock("next/dynamic", () => ({ default: () => () => <p>agents and chats</p> }));
vi.mock("next-intl", () => ({ useTranslations: () => (key: string) => key }));
vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => place.phone }));
vi.mock("@/hooks/use-edge-swipe", () => ({ useEdgeSwipe: vi.fn() }));
vi.mock("@/components/branding/branding-provider", () => ({
  useBranding: () => ({ appName: "AgenticOS" }),
}));
vi.mock("@/components/branding/brand-mark", () => ({ BrandMark: () => null }));
vi.mock("@/components/layout/app-sidebar", () => ({
  SidebarNav: ({ embeddedChats }: { embeddedChats: boolean }) => (
    <nav data-embedded={embeddedChats} />
  ),
}));
vi.mock("@/components/layout/sidebar-shell", () => ({
  SidebarShell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));
vi.mock("./notification-bell", () => ({ NotificationBell: () => null }));
vi.mock("./phone-route-prefetch", () => ({ PhoneRoutePrefetch: () => null }));
vi.mock("./responsive-chat-shell", () => ({ useResponsiveChatShell: () => null }));
vi.mock("@/stores", () => ({
  useSidebarStore: () => ({
    isOpen: true,
    open: vi.fn(),
    close: vi.fn(),
    drawerMode: "chat",
    setDrawerMode: vi.fn(),
  }),
}));

import { Sidebar } from "./sidebar";

beforeEach(() => {
  place.path = "/room";
  place.phone = true;
});

it.each(["/chat", "/inbox", "/room", "/pl/room"])(
  "lists agents and chats in a phone's drawer on %s",
  async (path) => {
    place.path = path;
    render(<Sidebar />);
    expect(await screen.findByText("agents and chats")).toBeVisible();
    expect(screen.getByRole("navigation")).toHaveAttribute("data-embedded", "true");
  },
);

it("leaves the chats out beside a wide window's rooms, which have their own list", () => {
  place.phone = false;
  render(<Sidebar />);
  expect(screen.queryByText("agents and chats")).not.toBeInTheDocument();
});
