import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { ArchiveKBDialog } from "./archive-kb-dialog";

const state = vi.hoisted(() => ({
  impact: null as {
    agents: { id: string; name: string; slug: string }[];
    hidden_agents: number;
  } | null,
  archive: vi.fn(),
}));
vi.mock("@/hooks/use-kb-archive", () => ({
  useKBArchiveImpact: () => ({ impact: state.impact, isLoading: false }),
  useKBArchive: () => ({ archive: { mutateAsync: state.archive, isPending: false } }),
}));

beforeEach(() => {
  state.impact = null;
  state.archive.mockReset();
});

it("names the live agents that bind the base, counts the rest, and archives", async () => {
  state.impact = { agents: [{ id: "a1", name: "Support", slug: "support" }], hidden_agents: 2 };
  state.archive.mockResolvedValue({});
  const onOpenChange = vi.fn();
  render(<ArchiveKBDialog kb={{ id: "kb1", name: "Handbook" }} open onOpenChange={onOpenChange} />);

  expect(screen.getByRole("link", { name: "Support" })).toHaveAttribute("href", "/agents/a1");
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
