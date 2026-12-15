import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { ArchiveSkillDialog } from "./archive-skill-dialog";

const state = vi.hoisted(() => ({
  impact: null as {
    agents: { id: string; name: string; slug: string }[];
    hidden_agents: number;
    sessions_cancelled: number;
    checks_cancelled: number;
  } | null,
  failed: false,
  archive: vi.fn(),
}));
vi.mock("@/hooks/use-skill-archive", () => ({
  useSkillArchiveImpact: () => ({
    impact: state.impact,
    current: state.impact !== null && !state.failed,
    failed: state.failed,
  }),
  useSkillArchive: () => ({ archive: { mutateAsync: state.archive, isPending: false } }),
}));

beforeEach(() => {
  state.impact = null;
  state.failed = false;
  state.archive.mockReset();
});

it("names the agents, says what it cancels, and archives", async () => {
  state.impact = {
    agents: [{ id: "a1", name: "Clerk", slug: "clerk" }],
    hidden_agents: 1,
    sessions_cancelled: 1,
    checks_cancelled: 2,
  };
  state.archive.mockResolvedValue({});
  const onOpenChange = vi.fn();
  render(
    <ArchiveSkillDialog skill={{ id: "s1", name: "tone" }} open onOpenChange={onOpenChange} />,
  );

  expect(screen.getByRole("link", { name: "Clerk" })).toHaveAttribute("href", "/agents/a1");
  expect(screen.getByText(/Restore it from Skills → Archived\.$/)).toBeVisible();
  expect(screen.getByText("and 1 agent you cannot see")).toBeVisible();
  expect(
    screen.getByText("Archiving cancels 1 improvement session and 2 checks that are running."),
  ).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Archive" }));

  expect(state.archive).toHaveBeenCalledWith("s1");
  expect(onOpenChange).toHaveBeenCalledWith(false);
});

it("lists nothing and holds the archive until it knows what archiving reaches", () => {
  render(<ArchiveSkillDialog skill={{ id: "s1", name: "tone" }} open onOpenChange={vi.fn()} />);
  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.queryByText(/Archiving cancels/)).toBeNull();
  expect(screen.getByRole("button", { name: "Archive" })).toBeDisabled();
});

it("says when what archiving reaches could not be read, and holds the archive", () => {
  state.failed = true;
  render(<ArchiveSkillDialog skill={{ id: "s1", name: "tone" }} open onOpenChange={vi.fn()} />);
  expect(
    screen.getByText("Could not read what archiving would stop. Close this and try again."),
  ).toBeVisible();
  expect(screen.getByRole("button", { name: "Archive" })).toBeDisabled();
});

it("stays open on a refusal and says nothing for a skill nothing uses", async () => {
  state.impact = { agents: [], hidden_agents: 0, sessions_cancelled: 0, checks_cancelled: 0 };
  state.archive.mockRejectedValue(new Error("refused"));
  const onOpenChange = vi.fn();
  render(
    <ArchiveSkillDialog skill={{ id: "s1", name: "tone" }} open onOpenChange={onOpenChange} />,
  );

  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.queryByText(/Archiving cancels/)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Archive" }));

  expect(onOpenChange).not.toHaveBeenCalledWith(false);
});
