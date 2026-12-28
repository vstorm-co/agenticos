import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import * as layout from "@/hooks/use-phone-layout";
import { ContextCard } from "./context-card";
import type { ContextFileSummary } from "@/types/providers";

// Its own spec covers the picker; a card only has to offer it for the right thing.
vi.mock("@/components/agents/add-to-agent", () => ({
  AddToAgent: ({ resource }: { resource: { kind: string; id: string } }) => (
    <span>{`add-to-agent ${resource.kind} ${resource.id}`}</span>
  ),
}));

const FILE: ContextFileSummary = {
  id: "c1",
  name: "glossary",
  description: "What the words mean.",
  format: "md",
  mode: "inject",
  enabled: true,
  visibility: "org",
  size_bytes: 2048,
  excerpt: "# Glossary\n\nARR - annual recurring revenue",
};

function renderCard(props: Partial<React.ComponentProps<typeof ContextCard>> = {}) {
  const onOpen = vi.fn();
  render(<ContextCard file={FILE} onOpen={onOpen} {...props} />);
  return { onOpen };
}

describe("ContextCard", () => {
  it("opens a phone row with its legacy team access and no preview", async ({ onTestFinished }) => {
    const phone = vi.spyOn(layout, "usePhoneLayout").mockReturnValue(true);
    onTestFinished(() => phone.mockRestore());
    const { onOpen } = renderCard({ file: { ...FILE, visibility: "team" } });
    const row = screen.getByRole("button", { name: "glossary" });
    expect(row).toHaveAccessibleDescription(/Team/);
    expect(screen.queryByText("ARR - annual recurring revenue")).toBeNull();
    await userEvent.click(row);
    expect(onOpen).toHaveBeenCalledOnce();
  });

  it("shows the file's name and description", () => {
    renderCard();
    expect(screen.getByText("glossary")).toBeInTheDocument();
    expect(screen.getByText(FILE.description!)).toBeInTheDocument();
  });

  it("leaves per-agent injected mode out of the shared library", () => {
    renderCard();
    expect(screen.queryByText("injected")).not.toBeInTheDocument();
  });

  it("leaves per-agent linked mode out of the shared library", () => {
    renderCard({ file: { ...FILE, mode: "link" } });
    expect(screen.queryByText("linked")).not.toBeInTheDocument();
  });

  it("leaves legacy availability out of the shared library", () => {
    renderCard({ file: { ...FILE, enabled: false } });
    expect(screen.queryByText("disabled")).not.toBeInTheDocument();
  });

  it("stays quiet about an enabled file", () => {
    renderCard();
    expect(screen.queryByText("disabled")).not.toBeInTheDocument();
  });

  it("does not repeat the file extension or size below the card", () => {
    renderCard();
    expect(screen.queryByText("MD")).toBeNull();
    expect(screen.queryByText(/KB/)).toBeNull();
  });

  it("renders without a description when there is none", () => {
    renderCard({ file: { ...FILE, description: null } });
    expect(screen.queryByText("What the words mean.")).not.toBeInTheDocument();
    expect(screen.getByText("glossary")).toBeInTheDocument();
  });

  it("opens the file when its name is clicked", async () => {
    const { onOpen } = renderCard();
    await userEvent.click(screen.getByText("glossary"));
    expect(onOpen).toHaveBeenCalled();
  });

  it("keeps destructive actions out of the preview card", () => {
    renderCard();
    expect(screen.queryByRole("button", { name: "Delete glossary" })).toBeNull();
    expect(screen.queryByText("Details")).toBeNull();
  });

  it("reads a markdown body's opening as a page", () => {
    renderCard();

    expect(screen.getByText("Glossary")).toBeInTheDocument();
    expect(screen.getByText("ARR - annual recurring revenue")).toBeInTheDocument();
  });

  it("shows a non-markdown body as it is, and a blank page for an empty one", () => {
    const { rerender } = render(
      <ContextCard
        file={{ ...FILE, format: "csv", excerpt: "term,meaning\nARR,revenue" }}

        onOpen={vi.fn()}
      />,
    );
    expect(screen.getByText(/term,meaning/)).toBeInTheDocument();

    rerender(
      <ContextCard
        file={{ ...FILE, excerpt: "" }}

        onOpen={vi.fn()}
      />,
    );
    expect(screen.queryByText(/term,meaning/)).toBeNull();
    expect(screen.queryByText("Glossary")).toBeNull();
  });
  it("offers to give the file to an agent", () => {
    renderCard();
    expect(screen.getByText("add-to-agent context c1")).toBeVisible();
  });
});

it("shows agent usage immediately alongside concise metadata", () => {
  renderCard({
    file: {
      ...FILE,
      used_by: [
        { id: "billing", name: "Billing" },
        { id: "support", name: "Support" },
      ],
    },
  });
  const usage = screen.getByText("Used by Billing, Support");
  expect(usage).toBeVisible();
  expect(usage.closest("details")).toBeNull();
  expect(screen.queryByText("Details")).toBeNull();
});

it("shows an unused resource's next step without opening Details", () => {
  renderCard({ file: { ...FILE, used_by: [] } });
  expect(screen.getByText("Not used by any agent yet")).toBeVisible();
});
