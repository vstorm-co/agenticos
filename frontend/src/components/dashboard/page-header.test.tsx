import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Building2 } from "lucide-react";
import { useState } from "react";
import { createPortal } from "react-dom";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { expect, it, vi } from "vitest";
import { PageHeader } from "./page-header";

vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: vi.fn(() => true) }));
vi.mock("@/components/onboarding/page-help", () => ({
  PageHelp: () => <button>Page help</button>,
}));

it("links the phone header to the nearest parent and clears it on leave", () => {
  const slot = document.createElement("div");
  slot.id = "mobile-back-slot";
  document.body.append(slot);
  try {
    const { unmount } = render(
      <PageHeader
        title="Run"
        breadcrumbs={[
          { label: "Workflows", href: "/workflows" },
          { label: "History", href: "/workflows/1/runs" },
          { label: "Run" },
        ]}
      />,
    );
    expect(slot.querySelector("a")).toHaveAttribute("href", "/workflows/1/runs");
    expect(slot).toHaveTextContent("History");
    unmount();
    expect(slot).toBeEmptyDOMElement();
  } finally {
    slot.remove();
  }
});

// jsdom exposes the element but does not implement native modal methods.
function phoneSheet() {
  const panel = document.querySelector("dialog");
  if (!panel) throw new Error("Missing action sheet");
  panel.showModal = () => {
    panel.open = true;
  };
  panel.close = () => {
    panel.open = false;
  };
  return panel;
}

it("closes native page actions by their grip without triggering a command", async () => {
  const remove = vi.fn();
  render(
    <PageHeader title="Workflows" secondaryActions={<button onClick={remove}>Delete</button>} />,
  );
  const panel = phoneSheet();
  Object.defineProperty(panel, "offsetHeight", { value: 160 });
  const toggle = screen.getByRole("button", { name: "More page actions" });
  await userEvent.click(toggle);
  const handle = panel.querySelector("[data-sheet-grip]");
  if (!handle) throw new Error("Missing grip");
  const finger = { pointerType: "touch", isPrimary: true, pointerId: 1 };
  fireEvent.pointerDown(handle, { ...finger, clientY: 10 });
  fireEvent.pointerMove(handle, { ...finger, clientY: 110 });
  fireEvent.pointerUp(handle, { ...finger, clientY: 110 });
  expect(panel.open).toBe(false);
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(remove).not.toHaveBeenCalled();
});

it("dismisses on the backdrop and keeps primary actions separate", async () => {
  render(
    <PageHeader
      title="Workflows"
      actions={<button>Create workflow</button>}
      secondaryActions={<button>Import workflow</button>}
    />,
  );
  const sheet = phoneSheet();
  const toggle = screen.getByRole("button", { name: "More page actions" });
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  await userEvent.click(toggle);
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  expect(sheet).toContainElement(screen.getByRole("button", { name: "Import workflow" }));
  expect(sheet).not.toContainElement(screen.getByRole("button", { name: "Create workflow" }));
  await userEvent.click(sheet);
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(sheet.open).toBe(false);
});

it("keeps a resource icon picker outside the heading's accessible name", () => {
  render(<PageHeader title="Orders" icon={<button>Change icon</button>} />);
  expect(screen.getByRole("heading", { name: "Orders" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Change icon" }).closest("h1")).toBeNull();
});

it("closes before a child opens its portalled form and keeps the owner mounted", async () => {
  function Share() {
    const [active, setActive] = useState(false);
    return (
      <>
        <button onClick={() => setActive(true)}>Share</button>
        {active && createPortal(<button>Send invitation</button>, document.body)}
      </>
    );
  }
  render(<PageHeader title="Architect" secondaryActions={<Share />} />);
  const sheet = phoneSheet();
  const toggle = screen.getByRole("button", { name: "More page actions" });
  await userEvent.click(toggle);
  await userEvent.click(screen.getByRole("button", { name: "Share" }));
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(sheet.open).toBe(false);
  expect(screen.getByRole("button", { name: "Send invitation" })).toBeVisible();
});

it("draws the page menu as a desktop '…' and as flat rows of the one phone menu", async () => {
  const remove = vi.fn();
  const exportSpec = vi.fn();
  vi.mocked(usePhoneLayout).mockReturnValueOnce(false);
  const header = (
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
    />
  );
  const { rerender } = render(header);
  // Desktop: one dropdown, aligned to the end so it never opens off-screen.
  await userEvent.click(screen.getByRole("button", { name: "More actions" }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Export" }));
  expect(exportSpec).toHaveBeenCalledOnce();

  // Switch layout with the same set of commands.
  rerender(<div>{header}</div>);
  phoneSheet();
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

it("leaves page walkthroughs out of phone headings and keeps explanatory summaries", () => {
  render(
    <PageHeader
      title="Overview"
      descriptionMode="summary"
      description="Monthly activity"
      help="Tips"
    />,
  );
  expect(screen.queryByText("Page help")).toBeNull();
  expect(screen.getByText("Monthly activity")).toBeVisible();
});
