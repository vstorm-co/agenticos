import { render, screen } from "@testing-library/react";
import { isValidElement, type ReactElement } from "react";
import { describe, expect, it, vi } from "vitest";
import DashboardLayout from "./layout";
import { AccountNotices } from "@/components/layout/account-notices";
import { AppSidebar } from "@/components/layout/app-sidebar";
import { MainViewport } from "@/components/layout/main-viewport";
import { StaleReadBanner } from "@/components/layout/stale-read-banner";
import { CredentialReviewPrompt } from "@/components/settings/acting-credentials";

vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("next/navigation")>()),
  usePathname: () => "/dashboard",
}));
interface FrameProps {
  children?: unknown;
  className?: string;
}
function find(
  node: unknown,
  matches: (element: ReactElement<FrameProps>) => boolean,
): ReactElement<FrameProps> | null {
  if (!isValidElement<FrameProps>(node)) return null;
  if (matches(node)) return node;
  const children = Array.isArray(node.props.children) ? node.props.children : [node.props.children];
  for (const child of children) {
    const hit = find(child, matches);
    if (hit) return hit;
  }
  return null;
}

describe("the dashboard's scroll container", () => {
  it("uses the positioned viewport for its content", () => {
    expect(
      find(DashboardLayout({ children: null }), (element) => element.type === MainViewport),
    ).not.toBeNull();
    render(<MainViewport>Content</MainViewport>);
    expect(screen.getByRole("main")).toHaveClass("relative");
  });
  it("scrolls within the screen-height shell", () => {
    const frame = find(
      DashboardLayout({ children: null }),
      (element) => element.props.className?.includes("h-[calc(var(--app-height") === true,
    );
    expect(frame).not.toBeNull();
    expect(frame?.props.className).toContain("top-[var(--app-top,0px)]");
    render(<MainViewport>Content</MainViewport>);
    expect(screen.getByRole("main")).toHaveClass("min-h-0", "flex-1", "overflow-auto");
  });
  it("leaves bottom spacing to the page rather than the scroll container", () => {
    render(<MainViewport>Content</MainViewport>);
    expect(screen.getByRole("main").className).not.toMatch(/(^|\s|:)pb-/);
  });
});

it("keeps account notices and their spacing outside the application layout", () => {
  const tree = DashboardLayout({ children: null });
  expect(find(tree, (el) => el.type === AccountNotices)).toBeNull();
  expect(find(tree, (el) => el.type === AppSidebar)).not.toBeNull();
  expect(
    find(tree, (el) => el.props.className?.includes("data-invitation-entry") === true),
  ).toBeNull();
});

it("says on every page when part of it stopped updating", () => {
  expect(
    find(DashboardLayout({ children: null }), (el) => el.type === StaleReadBanner),
  ).not.toBeNull();
});

it("offers the review a password change left open on every console page", () => {
  const tree = DashboardLayout({ children: null });
  expect(find(tree, (el) => el.type === CredentialReviewPrompt)).not.toBeNull();
});
