import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { OrganizationChatCostControl, PersonalChatCostControl } from "./chat-cost-controls";
import type { ChatCostPolicy } from "@/lib/console-experience-api";

const policy: ChatCostPolicy = {
  availability: true,
  organization_policy: "everyone",
  preference: null,
  permitted: true,
  effective: true,
};
it("lets the organization select a restricted audience", async () => {
  const onChange = vi.fn();
  render(<OrganizationChatCostControl value="everyone" disabled={false} onChange={onChange} />);
  await userEvent.click(screen.getByRole("combobox", { name: "Who sees costs in chat" }));
  await userEvent.click(screen.getByRole("option", { name: "People with access to spend" }));
  expect(onChange).toHaveBeenCalledWith("spend_privileged");
});
it("lets a person hide costs within their ceiling and go back to the default", async () => {
  const onChange = vi.fn();
  const view = render(
    <PersonalChatCostControl policy={policy} disabled={false} onChange={onChange} />,
  );
  const costs = screen.getByRole("switch", { name: "Show costs in my chats" });
  expect(costs).toBeChecked();
  expect(screen.getByText("Default")).toBeVisible();
  await userEvent.click(costs);
  expect(onChange).toHaveBeenLastCalledWith(false);
  view.rerender(
    <PersonalChatCostControl
      policy={{ ...policy, preference: false, effective: false }}
      disabled={false}
      onChange={onChange}
    />,
  );
  expect(screen.getByRole("switch", { name: "Show costs in my chats" })).not.toBeChecked();
  await userEvent.click(
    screen.getByRole("button", { name: "Use the default for Show costs in my chats" }),
  );
  expect(onChange).toHaveBeenLastCalledWith(null);
});
it("never offers an escape from an organization restriction", () => {
  render(
    <PersonalChatCostControl
      policy={{ ...policy, permitted: false, effective: false, preference: true }}
      disabled={false}
      onChange={vi.fn()}
    />,
  );
  expect(screen.getByRole("switch")).toBeDisabled();
  expect(screen.getByText(/hides chat costs for this account/)).toBeVisible();
});

it("keeps the compact header selector named, bounded and disabled while saving", () => {
  render(
    <OrganizationChatCostControl compact value="spend_privileged" disabled onChange={vi.fn()} />,
  );
  const control = screen.getByRole("combobox", { name: "Who sees costs in chat" });
  expect(control).toBeDisabled();
  expect(control.parentElement).toHaveClass("w-60", "max-w-full");
  expect(screen.getByText("Who sees costs in chat")).toHaveClass("sr-only");
});
