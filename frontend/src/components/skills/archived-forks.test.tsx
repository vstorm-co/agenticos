import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { SkillFork } from "@/types/skill-versions";
import { ArchivedForks } from "./archived-forks";

const state = vi.hoisted(() => ({
  listed: {
    forks: [] as SkillFork[],
    isLoading: false,
    error: null as Error | null,
  },
  asked: [] as boolean[],
  restore: { mutate: vi.fn(), isPending: false },
}));
vi.mock("@/hooks/use-skill-archive", () => ({
  useArchivedSkillForks: (_skillId: string, open: boolean) => {
    state.asked.push(open);
    return state.listed;
  },
  useSkillForkUnarchive: () => state.restore,
}));

const FORK = {
  id: "f1",
  name: "returns",
  archived_at: "2026-11-02T10:00:00Z",
} as unknown as SkillFork;

beforeEach(() => {
  vi.clearAllMocks();
  state.asked = [];
  state.listed = { forks: [FORK], isLoading: false, error: null };
});

describe("ArchivedForks", () => {
  it("reads the archived forks only once opened, and restores one", async () => {
    render(<ArchivedForks skillId="s1" canRestore />);
    expect(state.asked.every((open) => !open)).toBe(true);

    await userEvent.click(screen.getByText("Archived forks"));
    expect(state.asked.at(-1)).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "Restore" }));

    expect(screen.getByText("returns")).toBeVisible();
    expect(screen.getByText(/^Archived (?!forks)/)).toBeVisible();
    expect(state.restore.mutate).toHaveBeenCalledWith({ skillId: "s1", forkId: "f1" });
  });

  it("offers no Restore to a member who may not edit the skill", async () => {
    render(<ArchivedForks skillId="s1" canRestore={false} />);
    await userEvent.click(screen.getByText("Archived forks"));

    expect(screen.getByText("returns")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Restore" })).toBeNull();
  });

  it.each([
    [{ forks: [], isLoading: true, error: null }, "Loading archived forks…"],
    [{ forks: [], isLoading: false, error: null }, "This skill has no archived forks."],
    [{ forks: [], isLoading: false, error: new Error("down") }, "down"],
  ])("says what it found: %#", async (listed, text) => {
    state.listed = listed;
    render(<ArchivedForks skillId="s1" canRestore />);
    await userEvent.click(screen.getByText("Archived forks"));

    expect(screen.getByText(text)).toBeVisible();
  });
});
