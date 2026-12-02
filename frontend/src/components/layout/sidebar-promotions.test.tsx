import type { ComponentProps } from "react";
import { renderToString } from "react-dom/server";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { SidebarPromotionsRead } from "@/lib/sidebar-promotions-api";
import { SidebarPromotions } from "./sidebar-promotions";
vi.mock("next/link", () => ({
  default: ({ children, ...props }: ComponentProps<"a">) => <a {...props}>{children}</a>,
}));
const env = vi.hoisted(() => ({
  data: undefined as SidebarPromotionsRead | undefined,
  dismissDesktop: vi.fn(),
  dismissOnboarding: vi.fn(),
  dismissingDesktop: false,
  dismissingOnboarding: false,
  onboardingError: false,
}));
vi.mock("@/hooks/use-sidebar-promotions", () => ({ useSidebarPromotions: () => env }));
vi.mock("@/components/onboarding/onboarding-resume-link", () => ({
  useOnboardingResume: () => ({ href: "/onboarding" }),
}));
const response = (): SidebarPromotionsRead => ({
  user_id: "11111111-1111-4111-8111-111111111111",
  organization_id: null,
  server_time: "2026-11-29T10:00:00Z",
  refresh_at: null,
  items: [{ kind: "onboarding", scope: "deployment", snooze_days: 1 }, { kind: "desktop" }],
});
beforeEach(() => {
  env.data = response();
  env.dismissDesktop.mockClear();
  env.dismissOnboarding.mockClear();
});
it("renders no early desktop while the one server decision is unresolved", () => {
  env.data = undefined;
  const view = render(<SidebarPromotions />);
  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.queryByRole("button")).toBeNull();
  expect(screen.queryByText("1 of 2")).toBeNull();
  expect(view.container).toBeEmptyDOMElement();
  env.data = response();
  view.rerender(<SidebarPromotions />);
  expect(screen.getByRole("link", { name: "Set up the deployment" })).toBeVisible();
  expect(screen.getByRole("status")).toHaveTextContent("1 of 2");
  expect(screen.getByRole("button", { name: "Set up the deployment" })).toHaveAttribute(
    "aria-current",
    "true",
  );
  expect(screen.getByRole("button", { name: "AgenticOS on your desktop" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Remind me in 14 days" })).toBeNull();
});
it("uses the server's order and selects the named card by its marker", () => {
  const value = response();
  env.data = { ...value, items: [...value.items].reverse() };
  render(<SidebarPromotions />);
  const first = screen.getByRole("button", { name: "AgenticOS on your desktop" });
  const second = screen.getByRole("button", { name: "Set up the deployment" });
  expect(first).toHaveAttribute("aria-current", "true");
  expect(screen.getByRole("link", { name: "Get the desktop app" })).toBeVisible();
  fireEvent.click(second);
  expect(second).toHaveAttribute("aria-current", "true");
  expect(first).not.toHaveAttribute("aria-current");
  expect(screen.getByRole("status")).toHaveTextContent("2 of 2");
  expect(document.getElementById(first.getAttribute("aria-controls")!)).toHaveAttribute("inert");
  expect(screen.getByRole("link", { name: "Set up the deployment" })).toBeVisible();
  fireEvent.click(first);
  fireEvent.click(screen.getByRole("button", { name: "Remind me in 14 days" }));
  expect(env.dismissDesktop).toHaveBeenCalledOnce();
});
it("updates the active card when the track is swiped", () => {
  render(<SidebarPromotions />);
  const active = screen.getByRole("group", { name: "1 of 2" });
  const track = active.parentElement!;
  fireEvent.scroll(track, { target: { scrollLeft: 216 } });
  expect(screen.getByRole("status")).toHaveTextContent("1 of 2");

  Object.defineProperty(track, "clientWidth", { value: 216 });
  fireEvent.scroll(track, { target: { scrollLeft: 216 } });
  expect(screen.getByRole("button", { name: "AgenticOS on your desktop" })).toHaveAttribute(
    "aria-current",
    "true",
  );
  expect(screen.getByRole("link", { name: "Get the desktop app" })).toBeVisible();
});
it("names the marker for personal setup", () => {
  env.data = {
    ...response(),
    items: [{ kind: "onboarding", scope: "personal", snooze_days: 1 }, { kind: "desktop" }],
  };
  render(<SidebarPromotions />);
  expect(screen.getByRole("button", { name: "Make this workspace yours" })).toHaveAttribute(
    "aria-current",
    "true",
  );
});
it("does not resurrect a server-dismissed card or invent a fallback", () => {
  env.data = { ...response(), items: [] };
  const view = render(<SidebarPromotions />);
  expect(screen.queryByRole("link")).toBeNull();
  env.data = { ...response(), items: [{ kind: "desktop" }] };
  view.rerender(<SidebarPromotions />);
  expect(screen.getByRole("link", { name: "Get the desktop app" })).toBeVisible();
  expect(screen.queryByRole("status")).toBeNull();
  expect(screen.getAllByRole("button")).toHaveLength(1);
});
it("keeps only the server-provided onboarding shortcut on the collapsed rail", () => {
  const navigate = vi.fn();
  render(<SidebarPromotions collapsed onNavigate={navigate} />);
  fireEvent.click(screen.getByRole("link"));
  expect(navigate).toHaveBeenCalledOnce();
  expect(screen.queryByRole("button")).toBeNull();
});
it("adds no hydration copy of an unresolved decision", () => {
  env.data = undefined;
  expect(renderToString(<SidebarPromotions />)).toBe("");
});
