import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { carryQuickAnswer } from "@/lib/onboarding/quick-start";
import { useAuthStore } from "@/stores";
import type { User } from "@/types";
import { StartQuickSkeleton } from "./start-quick-skeleton";

const address = vi.hoisted(() => ({ search: "start-step=quick.access" }));

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(address.search),
}));
vi.mock("@/components/branding/branding-provider", () => ({
  useBranding: () => ({ appName: "AgenticOS" }),
}));

beforeEach(() => {
  address.search = "start-step=quick.access";
  useAuthStore.setState({
    user: { id: "owner", email: "owner@example.com", is_app_admin: true } as User,
  });
});

afterEach(() => {
  sessionStorage.clear();
  useAuthStore.setState({ user: null });
});

it("stands between two turns as the conversation resumes: the answer sent at the top, the agent typing", () => {
  // Creating the company switches the organization and the conversation loads
  // again, with the last answer anchored at the top of the view; a bare bar
  // where the answer stood moved everything under the reader twice.
  address.search = "start-step=quick.access";
  carryQuickAnswer("company", "Probe Labs");
  render(<StartQuickSkeleton conversation="quick" />);

  const answer = screen.getByText("Probe Labs");
  expect(answer.closest("[data-resumed]")).not.toBeNull();
  expect(screen.queryByText(/what is your company called/)).not.toBeInTheDocument();
  // The bar names the chapter and the step it loads, as the conversation will.
  expect(screen.getByText("Deployment · Sign-up")).toBeInTheDocument();
  expect(screen.getByText("4/15")).toBeInTheDocument();
  expect(screen.getByText("Open the app")).toBeInTheDocument();
});

it("anchors the language answer when the page reloads in it on the company's question", () => {
  address.search = "start-step=quick.company";
  carryQuickAnswer("language", "Polski");
  render(<StartQuickSkeleton conversation="quick" />);

  expect(screen.getByText("Polski").closest("[data-resumed]")).not.toBeNull();
});

it("anchors the company past the language once both were carried", () => {
  address.search = "start-step=quick.access";
  carryQuickAnswer("language", "Polski");
  carryQuickAnswer("company", "Probe Labs");
  render(<StartQuickSkeleton conversation="quick" />);

  expect(screen.getByText("Probe Labs").closest("[data-resumed]")).not.toBeNull();
  expect(screen.queryByText("Polski")).not.toBeInTheDocument();
});

it("counts an organization administrator's steps without the deployment's", () => {
  address.search = "start-step=quick.language";
  useAuthStore.setState({
    user: { id: "admin", email: "admin@example.com", is_app_admin: false } as User,
  });
  render(<StartQuickSkeleton conversation="quick" />);

  expect(screen.getByText("You · Language")).toBeInTheDocument();
  expect(screen.getByText("1/10")).toBeInTheDocument();
});

it("leaves the name out of the count for an account that already has one", () => {
  address.search = "start-step=quick.language";
  useAuthStore.setState({
    user: {
      id: "admin",
      email: "admin@example.com",
      full_name: "Ola",
      is_app_admin: false,
    } as User,
  });
  render(<StartQuickSkeleton conversation="quick" />);

  expect(screen.getByText("1/9")).toBeInTheDocument();
});

it("draws the answer's bar when nothing was carried", () => {
  render(<StartQuickSkeleton conversation="quick" />);

  expect(screen.queryByText("Probe Labs")).not.toBeInTheDocument();
  expect(document.querySelector('[data-onboarding-skeleton="quick"]')).not.toBeNull();
});
