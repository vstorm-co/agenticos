import { render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { carryQuickAnswer } from "@/lib/onboarding/quick-start";
import { StartQuickSkeleton } from "./start-quick-skeleton";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("start-step=quick.language"),
}));
vi.mock("@/components/branding/branding-provider", () => ({
  useBranding: () => ({ appName: "AgenticOS" }),
}));

afterEach(() => sessionStorage.clear());

it("stands between two turns as the conversation resumes: the answer sent at the top, the agent typing", () => {
  // Creating the company switches the organization and the conversation loads
  // again, with the last answer anchored at the top of the view; a bare bar
  // where the answer stood moved everything under the reader twice.
  carryQuickAnswer("company", "Probe Labs");
  render(<StartQuickSkeleton conversation="quick" />);

  const answer = screen.getByText("Probe Labs");
  expect(answer.closest("[data-resumed]")).not.toBeNull();
  expect(screen.queryByText(/what is your company called/)).not.toBeInTheDocument();
  // The bar names the step it loads, as the conversation will.
  expect(screen.getByText("Language")).toBeInTheDocument();
  expect(screen.getByText("2/6")).toBeInTheDocument();
  expect(screen.getByText("Open the app")).toBeInTheDocument();
});

it("draws the answer's bar when nothing was carried", () => {
  render(<StartQuickSkeleton conversation="quick" />);

  expect(screen.queryByText("Probe Labs")).not.toBeInTheDocument();
  expect(document.querySelector('[data-onboarding-skeleton="quick"]')).not.toBeNull();
});
