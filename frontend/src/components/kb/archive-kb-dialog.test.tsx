import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { ArchiveKBDialog } from "./archive-kb-dialog";

const state = vi.hoisted(() => ({
  impact: null as {
    agents: { id: string; name: string; slug: string }[];
    hidden_agents: number;
  } | null,
  failed: false,
  archive: vi.fn(),
}));
vi.mock("@/hooks/use-kb-archive", () => ({
  useKBArchiveImpact: () => ({
    impact: state.impact,
    current: state.impact !== null && !state.failed,
    failed: state.failed,
  }),
  useKBArchive: () => ({ archive: { mutateAsync: state.archive, isPending: false } }),
}));

beforeEach(() => {
  state.impact = null;
  state.failed = false;
  state.archive.mockReset();
});

it("names the live agents that bind the base, counts the rest, and archives", async () => {
  state.impact = { agents: [{ id: "a1", name: "Support", slug: "support" }], hidden_agents: 2 };
  state.archive.mockResolvedValue({});
  const onOpenChange = vi.fn();
  render(<ArchiveKBDialog kb={{ id: "kb1", name: "Handbook" }} open onOpenChange={onOpenChange} />);

  expect(screen.getByRole("link", { name: "Support" })).toHaveAttribute("href", "/agents/a1");
  expect(screen.getByText(/Restore it from Knowledge bases → Archived\.$/)).toBeVisible();
  expect(screen.getByText("and 2 agents you cannot see")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Archive" }));

  expect(state.archive).toHaveBeenCalledWith("kb1");
  expect(onOpenChange).toHaveBeenCalledWith(false);
});

it("stays open when the archive is refused, and lists nobody for an unbound base", async () => {
  state.impact = { agents: [], hidden_agents: 0 };
  state.archive.mockRejectedValue(new Error("refused"));
  const onOpenChange = vi.fn();
  render(<ArchiveKBDialog kb={{ id: "kb1", name: "Handbook" }} open onOpenChange={onOpenChange} />);

  expect(screen.queryByRole("link")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Archive" }));

  expect(onOpenChange).not.toHaveBeenCalledWith(false);
});

it("cannot be confirmed before it knows which agents bind the base", () => {
  render(<ArchiveKBDialog kb={{ id: "kb1", name: "Handbook" }} open onOpenChange={vi.fn()} />);

  expect(screen.getByRole("button", { name: "Archive" })).toBeDisabled();
});

it("says so, and cannot be confirmed, when the agents could not be read", () => {
  state.failed = true;
  render(<ArchiveKBDialog kb={{ id: "kb1", name: "Handbook" }} open onOpenChange={vi.fn()} />);

  expect(
    screen.getByText("Could not read which agents bind this base. Close this and try again."),
  ).toBeVisible();
  expect(screen.getByRole("button", { name: "Archive" })).toBeDisabled();
});
