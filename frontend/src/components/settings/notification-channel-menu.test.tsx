import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { NotificationChannelMenu } from "./notification-channel-menu";

it("names the channel and its counts on the trigger and shows the state as the menu's first line", async () => {
  render(
    <NotificationChannelMenu
      channel="email"
      summary={{ on: 20, total: 28 }}
      disabled={false}
      onApply={vi.fn()}
    />,
  );
  const trigger = screen.getByRole("button", { name: "Email: 20 of 28 on" });
  expect(trigger).toHaveAttribute("data-summary", "mixed");

  await userEvent.click(trigger);

  expect(screen.getByText("20 of 28 on")).toBeInTheDocument();
});

it("offers only the platform's own name in the compact trigger", () => {
  render(
    <NotificationChannelMenu
      channel="slack"
      summary={{ on: 0, total: 3 }}
      disabled={false}
      onApply={vi.fn()}
      compact
    />,
  );

  expect(screen.getByRole("button", { name: "Slack: All off" })).toBeInTheDocument();
});

it("reports the choice and leaves a disabled trigger shut", async () => {
  const onApply = vi.fn();
  const { rerender } = render(
    <NotificationChannelMenu
      channel="push"
      summary={{ on: 3, total: 3 }}
      disabled={false}
      onApply={onApply}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Push: All on" }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Turn off for all events" }));
  expect(onApply).toHaveBeenCalledWith(false);
  await userEvent.keyboard("{Escape}");

  rerender(
    <NotificationChannelMenu
      channel="push"
      summary={{ on: 0, total: 3 }}
      disabled
      onApply={onApply}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Push: All off" }));
  await waitFor(() => expect(screen.queryByRole("menuitem")).not.toBeInTheDocument());
});

it("offers nothing to change before the list has loaded", async () => {
  render(
    <NotificationChannelMenu
      channel="in_app"
      summary={{ on: 0, total: 0 }}
      disabled={false}
      onApply={vi.fn()}
    />,
  );

  expect(screen.getByRole("button", { name: "In-app" })).toHaveAttribute("data-summary", "none");
  await userEvent.click(screen.getByRole("button", { name: "In-app" }));
  expect(screen.getByRole("menuitem", { name: "Turn on for all events" })).toHaveAttribute(
    "aria-disabled",
    "true",
  );
  expect(screen.getByRole("menuitem", { name: "Turn off for all events" })).toHaveAttribute(
    "aria-disabled",
    "true",
  );
});
