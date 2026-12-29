import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Period } from "@/lib/dashboard/period";
import { CardContext } from "./card-context";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "./widget-states";

const allowed = vi.hoisted(() => ({ value: true }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => allowed.value }),
}));

const PERIOD: Period = { preset: "30d", from: "2026-07-07", to: "2026-08-05" };

beforeEach(() => {
  allowed.value = true;
});

describe("an empty card", () => {
  it("that never held anything says how to begin, to whoever may", () => {
    const { rerender } = render(<WidgetEmpty widget="tables" />);
    expect(screen.getByText("No tables yet")).toBeVisible();
    expect(screen.getByRole("link")).toHaveAttribute("href", expect.stringContaining("/tables"));

    allowed.value = false;
    rerender(<WidgetEmpty widget="tables" />);
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("for this window only offers a wider one, never 'no runs yet'", async () => {
    const onWiden = vi.fn();
    const { rerender } = render(
      <CardContext value={{ onWiden }}>
        <WidgetEmpty widget="agents" period={PERIOD} />
      </CardContext>,
    );
    expect(screen.getByText("Nothing in the last 30 days")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Show 90 days" }));
    expect(onWiden).toHaveBeenCalledOnce();

    // A card with its own window does not follow the page's, and 90 days is the widest.
    rerender(
      <CardContext value={{ onWiden }}>
        <WidgetEmpty widget="agents" period={PERIOD} options={{ period: "30d" }} />
        <WidgetEmpty widget="agents" period={{ ...PERIOD, preset: "90d" }} />
      </CardContext>,
    );
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("narrowed to one agent or person says so", () => {
    render(
      <>
        <WidgetEmpty widget="agents" period={PERIOD} options={{ agentId: "a" }} />
        <WidgetEmpty widget="agents" period={PERIOD} options={{ userId: "u" }} />
      </>,
    );
    expect(screen.getByText(/this agent/)).toBeVisible();
    expect(screen.getByText(/this person/)).toBeVisible();
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("with good news has nothing to do", () => {
    render(<WidgetEmpty widget="my-waiting" />);
    expect(screen.getByText("Nothing is waiting for you")).toBeVisible();
    expect(screen.queryByRole("link")).toBeNull();
  });
});

it("a failed read says so and retries alone", async () => {
  const onRetry = vi.fn();
  render(<WidgetErrorBody onRetry={onRetry} />);
  expect(screen.getByText("Couldn't load this")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(onRetry).toHaveBeenCalledOnce();
});

it("a card being read is announced as loading", () => {
  render(<WidgetSkeleton />);
  expect(screen.getByRole("status")).toBeInTheDocument();
});
