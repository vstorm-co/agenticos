import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { OnboardingReminderCard, type OnboardingReminderView } from "./onboarding-reminder";

const reminder = (): OnboardingReminderView => ({
  href: "/onboarding?scope=personal",
  scope: "personal",
  snoozeDays: 3,
  dismiss: vi.fn(),
  dismissing: false,
  failed: false,
});
it("renders the server's scope and snooze choice and delegates the write", () => {
  const value = reminder();
  render(<OnboardingReminderCard reminder={value} />);
  expect(screen.getByRole("link", { name: "Finish setup" })).toHaveAttribute("href", value.href);
  fireEvent.click(screen.getByRole("button", { name: "Remind me in 3 days" }));
  expect(value.dismiss).toHaveBeenCalledOnce();
});
it.each(["deployment", "organization"] as const)(
  "keeps shared %s setup available without a personal dismissal",
  (scope) => {
    render(<OnboardingReminderCard reminder={{ ...reminder(), scope }} />);
    // One short line; which stage is left is the link's name.
    const name = scope === "deployment" ? "Set up the deployment" : "Set up the organization";
    expect(screen.getByRole("link", { name })).toHaveTextContent("Finish setup");
    expect(screen.queryByRole("button")).toBeNull();
  },
);
it("preserves the collapsed navigation shortcut without another eligibility read", () => {
  const navigate = vi.fn();
  render(<OnboardingReminderCard reminder={reminder()} collapsed onNavigate={navigate} />);
  fireEvent.click(screen.getByRole("link"));
  expect(navigate).toHaveBeenCalledOnce();
  expect(screen.queryByRole("button")).toBeNull();
});
it("keeps the pending write disabled and reports a refused save", () => {
  const value = reminder();
  const view = render(<OnboardingReminderCard reminder={{ ...value, dismissing: true }} />);
  expect(screen.getByRole("button")).toBeDisabled();
  view.rerender(<OnboardingReminderCard reminder={{ ...value, failed: true }} />);
  expect(screen.getByRole("alert")).toBeVisible();
  expect(screen.getByRole("button")).toBeEnabled();
});
it("shows how far the setup has got, and fills its hairline to the steps behind", () => {
  const { container } = render(
    <OnboardingReminderCard reminder={{ ...reminder(), progress: { done: 3, total: 5 } }} />,
  );
  expect(screen.getByRole("link", { name: "Finish setup, 3 of 5" })).toBeVisible();
  const fill = container.querySelector<HTMLElement>("[style]");
  expect(fill?.style.inlineSize).toBe("60%");
});
