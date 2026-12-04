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

it("stands between two turns as the conversation stood: the question, its hint and the answer sent", () => {
  // Creating the company switches the organization and the conversation loads
  // again; a bare bar where the answer stood, and the question without its
  // hint, moved everything under the reader twice.
  carryQuickAnswer("company", "Probe Labs");
  render(<StartQuickSkeleton conversation="quick" />);

  expect(
    screen.getByText(
      "Hi! I'll set this up with you in a few quick questions. First: what is your company called?",
    ),
  ).toBeInTheDocument();
  expect(screen.getByText(/It names the workspace your team joins/)).toBeInTheDocument();
  expect(screen.getByText("Probe Labs")).toBeInTheDocument();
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
