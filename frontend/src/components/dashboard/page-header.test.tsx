import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Building2 } from "lucide-react";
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

it("draws the page menu as a desktop '…' and as flat rows of the one phone menu", async () => {
  const remove = vi.fn();
  const exportSpec = vi.fn();
  render(
    <PageHeader
      title="Support agent"
      secondaryActions={<button>Test</button>}
      menu={[
        { kind: "item", label: "Export", onSelect: exportSpec },
        false,
        { kind: "separator" },
        { kind: "item", label: "Delete", onSelect: remove, destructive: true },
        { kind: "separator" },
      ]}
    />,
  );
  // Desktop: one dropdown, aligned to the end so it never opens off-screen.
  await userEvent.click(screen.getByRole("button", { name: "More actions" }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Export" }));
  expect(exportSpec).toHaveBeenCalledOnce();

  // Phone: the same entries under the secondary actions, with no menu inside the menu.
  const toggle = screen.getByRole("button", { name: "More page actions" });
  expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
  await userEvent.click(toggle);
  const panel = document.querySelector("[data-secondary-actions]")!;
  expect(panel.querySelector('[aria-haspopup="menu"]')).toBeNull();
  // One separator after Test, one before Delete; the trailing one drops out.
  expect(panel.querySelectorAll('[role="separator"]')).toHaveLength(2);
  await userEvent.click(screen.getByRole("button", { name: "Delete" }));
  expect(remove).toHaveBeenCalledOnce();
  expect(toggle).toHaveAttribute("aria-expanded", "false");
});

it("offers the phone menu for a page with only menu entries", () => {
  render(<PageHeader title="Handbook" menu={[{ kind: "link", label: "Docs", href: "/docs" }]} />);
  expect(screen.getByRole("button", { name: "More page actions" })).toBeInTheDocument();
});

it("refuses a menu nested in the secondary actions, in development", () => {
  const error = vi.spyOn(console, "error").mockImplementation(() => undefined);
  render(
    <PageHeader title="Vault" secondaryActions={<button aria-haspopup="menu">Connect</button>} />,
  );
  expect(error).toHaveBeenCalledWith(expect.stringContaining("pass it as `menu`"));
  error.mockRestore();
});

it("marks who the page's thing is for on its icon, or after the title without one", () => {
  const { rerender } = render(
    <PageHeader
      title="Sales pipeline"
      icon={<span data-testid="icon" />}
      access={{ icon: Building2, label: "Organization" }}
    />,
  );
  const mark = screen.getByRole("img", { name: "Organization" });
  expect(mark).toHaveAttribute("title", "Organization");
  expect(mark.parentElement).toContainElement(screen.getByTestId("icon"));
  expect(mark.closest("h1")).toBeNull();

  rerender(<PageHeader title="Golden set" access={{ icon: Building2, label: "Private" }} />);
  expect(screen.getByRole("img", { name: "Private" })).toBeVisible();
});
