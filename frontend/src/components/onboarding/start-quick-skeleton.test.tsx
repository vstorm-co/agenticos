import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { StartQuickSkeleton } from "./start-quick-skeleton";

const address = vi.hoisted(() => ({ search: "" }));

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(address.search),
}));
vi.mock("@/components/branding/branding-provider", () => ({
  useBranding: () => ({ appName: "AgenticOS" }),
}));

beforeEach(() => {
  address.search = "";
});

const segments = (view: HTMLElement) =>
  [...view.querySelectorAll("[data-onboarding-skeleton] [class*=segments] > span")].map((segment) =>
    segment.getAttribute("data-state"),
  );

it("holds the first run's place: its bar on the first of four steps, the way out, no composer", () => {
  const { container } = render(<StartQuickSkeleton conversation="quick" />);
  expect(container.querySelector('[data-onboarding-skeleton="quick"]')).toHaveAttribute(
    "aria-busy",
    "true",
  );
  expect(segments(container)).toEqual(["current", null, null, null]);
  expect(screen.getByText("Open the app")).toBeInTheDocument();
});

it.each([
  ["first.task", ["done", "done", "current", null]],
  // A result needs a task just sent, so the page opens on the task.
  ["first.result", ["done", "done", "current", null]],
  // Connecting needs a source, so the page opens on the source.
  ["first.connect", ["current", null, null, null]],
])("loads %s where that page will open", (step, expected) => {
  address.search = `start-step=${step}`;
  const { container } = render(<StartQuickSkeleton conversation="quick" />);
  expect(segments(container)).toEqual(expected);
});

it("counts a member's own questions from the address", () => {
  address.search = "start-plan=name,role,task&start-step=member.role";
  const { container } = render(<StartQuickSkeleton conversation="member" />);
  expect(container.querySelector('[data-onboarding-skeleton="member"]')).not.toBeNull();
  expect(segments(container).length).toBeGreaterThan(0);
});
