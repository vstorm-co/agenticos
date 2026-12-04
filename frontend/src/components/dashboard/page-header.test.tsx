import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createPortal } from "react-dom";
import { expect, it, vi } from "vitest";
import { PageHeader } from "./page-header";

vi.mock("@/components/onboarding/page-help", () => ({ PageHelp: () => null }));

it("opens secondary commands without replacing the primary action and closes on Escape", async () => {
  const command = vi.fn();
  render(
    <PageHeader
      title="Workflows"
      actions={<button>Create workflow</button>}
      secondaryActions={<button onClick={command}>Import workflow</button>}
    />,
  );
  const toggle = screen.getByRole("button", { name: "More page actions" });
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  await userEvent.click(toggle);
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  await userEvent.click(screen.getByRole("button", { name: "Import workflow" }));
  expect(command).toHaveBeenCalledOnce();
  expect(screen.getByRole("button", { name: "Create workflow" })).toBeInTheDocument();
  await userEvent.keyboard("{Escape}");
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(toggle).toHaveFocus();
  await userEvent.click(toggle);
  await userEvent.click(screen.getByRole("heading", { name: "Workflows" }));
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  await userEvent.click(document.body);
  expect(toggle).toHaveAttribute("aria-expanded", "false");
});

it("keeps a resource icon picker outside the heading's accessible name", () => {
  render(<PageHeader title="Orders" icon={<button>Change icon</button>} />);
  expect(screen.getByRole("heading", { name: "Orders" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Change icon" }).closest("h1")).toBeNull();
});

it("keeps secondary actions expanded while their portalled menu handles a tap", async () => {
  const choose = vi.fn();
  render(
    <PageHeader
      title="Architect"
      secondaryActions={createPortal(<button onClick={choose}>Share</button>, document.body)}
    />,
  );
  const toggle = screen.getByRole("button", { name: "More page actions" });
  await userEvent.click(toggle);
  await userEvent.click(screen.getByRole("button", { name: "Share" }));
  expect(choose).toHaveBeenCalledOnce();
  expect(toggle).toHaveAttribute("aria-expanded", "true");
});
